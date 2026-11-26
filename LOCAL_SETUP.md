# Strathmore Solve local account preview

This Flask and SQLite service is a **localhost-only development preview**, separate from the public Scholars site. It does not connect to the Strathmore Management System.

## Run on Windows

From PowerShell in this folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:SOLVE_ENV = "development"
$env:SOLVE_BASE_URL = "http://127.0.0.1:5000"
$env:SOLVE_EMAIL_MODE = "console"
$env:SOLVE_ALLOW_UNVERIFIED_LOGIN = "1"
$env:SOLVE_SESSION_COOKIE_NAME = "session"
$env:SOLVE_COORDINATOR_EMAILS = "your-authorized-coordinator@strathmore.edu"
$env:SOLVE_FACULTY_EMAILS = "authorized-faculty@strathmore.edu"
$env:SOLVE_PARTNER_EMAILS = "authorized-partner@strathmore.edu"
python .\solve_server.py
```

Open `http://127.0.0.1:5000`. The local preview flag allows password-authenticated sign-in without email verification so you can inspect the app; the UI marks these sessions as unverified. It must never be enabled in production. In console mode, no email is sent: development verification and password-reset links are printed in the server console. Use fictional accounts only in this mode; the console link is not proof of control of a real inbox. The SQLite database is created under `data\` and is ignored by Git.

If the page says the server returned an unreadable response, check that the server is running and that the browser URL starts with `http://127.0.0.1:5000/`. Opening `capstone-prototype.html` directly as a `file://` URL cannot reach the account service.

If sign-in says the email or password is invalid, first use the same local server URL and SQLite database where the account was registered. The default app at port 5000 uses `data\strathmore_solve.sqlite3`; the optional port-5001 demo uses a separate database, so accounts are not shared between them. To explicitly run the main database, set `$env:SOLVE_DATABASE = "$PWD\data\strathmore_solve.sqlite3"` before starting the server. If the password itself needs changing, use **Reset password** on that same instance; in local console-email mode, open the one-time reset link printed in that server's terminal.

## Account and access rules

- Signup and sign-in require an `@strathmore.edu` address. Production account activation requires a single-use email link, valid for 24 hours.
- The sign-in role picker does not grant access. Student accounts self-register; coordinator, faculty, and partner roles are assigned through the matching server-side email allowlist or a `user_roles` record. One account may have several roles; each session uses only the selected role.
- Domain and inbox verification confirm control of a Strathmore-domain email, not current student enrollment. The admission number is self-reported; use institutional SSO or an approved student-roster check if verified enrollment is required.
- Passwords are hashed; CSRF tokens, HTTP-only session cookies, and server-side authorization protect account and coordinator routes.
- Coordinator access requires an exact address in `SOLVE_COORDINATOR_EMAILS`; faculty and partner access use their respective allowlists. Add one address to multiple lists to grant several roles.
- Only students can apply. Coordinators review applications and turn partner briefs into published challenges. Student teams track five project milestones and may request optional faculty reviews without blocking their work. Coordinators explicitly assign faculty to projects; faculty dashboards and APIs are limited to those assignments. Assigned faculty can review milestones and deliverables, keep supervision logs, request revisions, score final outcomes, approve partner handoffs, or terminate a project. Coordinators do not receive faculty evaluation authority.
- Signed-in users can submit ideas, research proposals, community initiatives, challenges, and other project concepts. New submissions are private by default and reviewed by coordinators; university-visible submissions appear on the Idea Wall only after approval. Coordinators can request more information, decline, approve, or convert an approved submission into a published challenge while retaining its submission record. University users can express interest, bookmark approved ideas, and comment. Submission-form attachments are not enabled.
- The Idea Wall can be sorted by recent activity or interest. University users can send collaboration requests; idea owners can accept or decline them, and both sides can track the saved status under Collaboration requests. Partner accounts do not have Idea Wall access.
- Discover searches and filters published opportunities and approved ideas, with pagination, featured/trending sections, skill-based recommendations, details, deadlines, and application links. Support, interest, bookmarks, and shares for ideas and projects, plus threaded comments/replies on Idea Wall ideas, are persisted in SQLite; notifications surface interest and collaboration activity to the relevant users.
- Published projects can advertise open collaboration roles and required skills. Students may request to join; the project owner or an authorized coordinator must approve before the student is added to the team and granted Launchpad access.
- The project Launchpad provides project-scoped task boards and comments, discussions and replies, private shared documents and folders, research references and notes, brainstorm ideas and votes, budgets and expenses, meeting notes and follow-up tasks, milestones with optional evidence/revision review, deliverables with faculty revision/approval, templates, timelines, and an activity feed. Each update persists in SQLite and important project events create notifications. Progress combines completed tasks and milestones; task completion remains separate from supervisor approval.
- Faculty supervision records include meetings, reviews, guidance, risks, announcements, recommendations, actions, and follow-up dates. Faculty-private records are excluded from student and partner views. Partner dashboards expose submitted-brief status history, coordinator feedback, approved progress summaries, approved final deliverables, structured partner feedback, and handoff acknowledgement; they do not expose academic evaluations or private team material. Partners can respond to coordinator requests for additional brief information.
- Final outcomes require at least one approved final deliverable and a separate faculty evaluation with a configurable rubric. An approved evaluation creates a partner handoff or records internal completion when there is no partner. Partner acknowledgement completes an external handoff; partner satisfaction feedback remains separate from academic approval. Faculty can also record and resolve project escalations; project termination requires an explicit faculty decision and reason.
- Students can maintain an academic profile and build a portfolio from recorded project activity, earned achievements, faculty-verified contributions, and faculty-released final deliverables. Achievements are awarded only by persisted actions, not by opening a page. Portfolios are private by default; University portfolios are available to signed-in students, faculty, and coordinators (not partners), while Public portfolios use an unguessable link. Students choose what to include and can opt out of public recognition. Public deliverables require faculty release and a completed project/handoff; private team or academic records are not included.
- The notification centre stores in-app notifications in SQLite, supports pagination/read status, and has per-category preferences. Optional email delivery requires SMTP to be configured and enabled by the user; otherwise in-app notifications continue to work. Email is queued in the database and is never sent in console-preview mode.
- Project files are stored outside the static web directory in `data\project-documents\` by default. Access is checked against project membership on every download; uploads allow supported PDF, Office, CSV, TXT, and image formats, up to 10 MB per file and 100 MB per project. To use a different private storage directory, set `SOLVE_PROJECT_DOCUMENT_DIR` in the server environment and ensure only the application account can read it.
- SQLite schema changes are versioned in `schema_migrations` and applied transactionally. The current schema is version 6. On an existing database, stop the app and make a separate copy first; startup creates and integrity-checks a migration backup in `data\backups\` before applying outstanding migrations. Start the updated `solve_server.py`, verify the startup logs and run the test suite before using the app. Migration 5 adds faculty supervision, evaluation, handoff, partner feedback/submission tracking, escalation records, and deliverable revision history. Migration 6 adds student profiles, portfolio selections, achievement/contribution records, notification preferences/email queue, and task attribution for verified activity. Existing faculty are not automatically assigned projects: a coordinator must grant project-level access. These local snapshots are migration safeguards, not managed backups.
- Flask session cookies are host-scoped rather than port-scoped. When running a second local instance on another port, give it a separate database and set a distinct `SOLVE_SESSION_COOKIE_NAME` (for example, `solve_demo_session`) to avoid signing the other instance out. To run the isolated demo database on port 5001:

  ```powershell
  $env:SOLVE_DATABASE = "$PWD\data\demo-e2e\strathmore_solve.sqlite3"
  $env:SOLVE_PORT = "5001"
  $env:SOLVE_BASE_URL = "http://127.0.0.1:5001"
  $env:SOLVE_SESSION_COOKIE_NAME = "solve_demo_session"
  python .\solve_server.py
  ```
- The student Launchpad includes curated planning, research, prototyping, and coding resources. Solve AI is a local guide demo—not a connected language model—and can read the student’s project details through the local app; it sends no data to an external AI service.
- Applications require a signed-in, verified student, selected skills, and a 150–250-word motivation letter describing the skills they bring and how they would approach the problem. Project access in Launchpad requires coordinator approval.
- Students without an approved project see clearly labelled, fictional project previews in Launchpad; previews do not create or change account applications.
- Only approved participants can offer a solution, and the server enforces this requirement. Accepting a solution proposal does not itself grant project membership or Launchpad access. Clearly labelled sample proposals on the default Strathmore projects are demo data.
- Account deletion removes the student profile and their applications. After faculty complete or terminate all project cycles associated with a student, the profile and applications are automatically deleted after 365 days. New project participation restarts that retention period.

## Before any real student data or public launch

Do not use local console-email mode or unverified preview sign-in for real students. Arrange the Strathmore-authorized mail relay privately and set `SOLVE_EMAIL_MODE=smtp` plus its connection settings in the server environment. Never put relay passwords or a production secret key in this file, source control, or chat.

The local SQLite database is not an approved production datastore: it is not encrypted at rest, replicated, or operated as an institutional service. Migration snapshots are local files and do not provide managed backup or recovery. Before collecting real data or publishing, have Strathmore IT/security and the responsible data-protection office approve hosting, database encryption/backups, retention, privacy notice/contact, incident handling, and the authorized coordinator list. Production mode refuses to start without an explicit secret key and SMTP relay, but this alone is not a production security approval.
