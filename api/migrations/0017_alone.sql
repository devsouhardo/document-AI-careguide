-- A worker died while it had this task, so the task may have ended it. It then runs with nothing
-- beside it until it is done or has failed, also after a pause or another try.
ALTER TABLE jobs ADD COLUMN alone boolean NOT NULL DEFAULT false;
