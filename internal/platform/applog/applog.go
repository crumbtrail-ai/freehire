// Package applog is the one way the API writes a log line. Every line carries its level and
// where it came from, so a reader can filter by both.
package applog

import (
	"context"
	"fmt"
	"log/slog"
	"runtime"
	"time"
)

// Printf logs something that went wrong without failing the request.
func Printf(format string, args ...any) {
	ctx, h := context.Background(), slog.Default().Handler()
	if !h.Enabled(ctx, slog.LevelWarn) {
		return
	}
	var pcs [1]uintptr
	runtime.Callers(2, pcs[:])
	_ = h.Handle(ctx, slog.NewRecord(time.Now(), slog.LevelWarn, fmt.Sprintf(format, args...), pcs[0]))
}
