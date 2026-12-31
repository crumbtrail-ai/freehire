// Package crumbtrail is the app's own part of its request recorder, for the live app and for the
// private copy a check starts.
//
//   - On the live app every answer to a recorded request says who was signed in, in one header.
//     The recorder takes that header off again, so callers never see it.
//   - On a private copy, during a check, a recorded request runs as the person who made it. That
//     needs a key in CRUMBTRAIL_REPLAY_KEY, which the live app never has, and a mark that a check
//     writes into the database of its copy. Without both, nothing here lets anybody in.
//
// Nothing is stored, nobody is called, and a failure in here never fails a request.
package crumbtrail

import (
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"log"
	"os"
	"strconv"
	"strings"
	"sync/atomic"
	"time"

	"github.com/gofiber/fiber/v2"
	"github.com/jackc/pgx/v5"

	"github.com/strelov1/freehire/internal/identity/auth"
	"github.com/strelov1/freehire/internal/platform/regexp"
)

const minKeyLen = 32

var (
	liveID   = regexp.MustCompile("^[0-9a-f]{1,16}\\.[0-9]{1,20}$")
	replayID = regexp.MustCompile("^s\\.[0-9]{1,18}$")
)

// Database is the one query this package asks (satisfied by *pgxpool.Pool).
type Database interface {
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
}

// Identity is the middleware. It stands before everything that asks who is signed in.
func Identity(database Database, issuer *auth.Issuer) fiber.Handler {
	key := os.Getenv("CRUMBTRAIL_REPLAY_KEY")
	if key != "" {
		log.Printf("CRITICAL: CRUMBTRAIL_REPLAY_KEY is set. It belongs on the private copy of a check only, never on a live app.")
	}
	p := &piece{database: database, issuer: issuer}
	if len(key) >= minKeyLen {
		p.key = key
	}
	return p.handle
}

type piece struct {
	database Database
	issuer   *auth.Issuer
	key      string
	onCopy   atomic.Bool // a yes is remembered, a no is asked again
}

func (p *piece) handle(c *fiber.Ctx) error {
	parts := strings.Split(string(c.Request().Header.Peek("X-Crumbtrail-Request")), ",")
	id := strings.TrimSpace(parts[len(parts)-1])
	live, replay := liveID.MatchString(id), p.key != "" && replayID.MatchString(id)
	if replay && p.isCopy(c.Context()) {
		p.runAs(c)
	} else if !live {
		return c.Next()
	}
	err := c.Next()
	if user, ok := auth.UserID(c); ok {
		c.Set("X-Crumbtrail-User", strconv.FormatInt(user, 10))
	}
	return err
}

// isCopy reports whether the app's own database holds the mark of this key.
func (p *piece) isCopy(ctx context.Context) bool {
	if p.onCopy.Load() {
		return true
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	digest := sha256.Sum256([]byte(p.key))
	var one int
	err := p.database.QueryRow(ctx, "select 1 from crumbtrail_scan.copy_mark where key_digest = $1", hex.EncodeToString(digest[:])).Scan(&one)
	if err == nil {
		p.onCopy.Store(true)
	}
	return err == nil
}

// runAs gives this one request a session cookie of the user it names. Nothing is written and the
// cookie is never sent to anybody.
func (p *piece) runAs(c *fiber.Ctx) {
	given := c.Request().Header.Peek("X-Crumbtrail-Replay-Key")
	if subtle.ConstantTimeCompare(given, []byte(p.key)) != 1 {
		return
	}
	user, err := strconv.ParseInt(c.Get("X-Crumbtrail-Run-As"), 10, 64)
	if err != nil {
		return
	}
	ctx, cancel := context.WithTimeout(c.Context(), 2*time.Second)
	defer cancel()
	var version int32
	if err := p.database.QueryRow(ctx, "select token_version from users where id = $1", user).Scan(&version); err != nil {
		return
	}
	token, err := p.issuer.Issue(user, version)
	if err != nil {
		return
	}
	c.Request().Header.SetCookie(auth.CookieName, token)
}
