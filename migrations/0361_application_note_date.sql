-- When the person last changed the note on an application. The board shows it next to the note.
-- NULL for a note written before this column: nobody knows when that was.
ALTER TABLE applications ADD COLUMN notes_updated_at timestamptz;

COMMENT ON COLUMN applications.notes_updated_at IS
    'When notes last changed. NULL when never, or before migration 0361.';
