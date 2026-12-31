package jobtracking

import "testing"

func TestTidyNotes(t *testing.T) {
	in := "  Call  Anna\tback "
	if got := tidyNotes(&in); *got != "Call Anna back" {
		t.Errorf("tidyNotes = %q", *got)
	}
	if tidyNotes(nil) != nil {
		t.Error("nil means leave the notes alone")
	}
}
