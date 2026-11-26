import hashlib
import hmac
import io
import json
import os
import secrets
import smtplib
import sqlite3
import ssl
import sys
import textwrap
import uuid
import zipfile
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote

from flask import Flask, Response, g, jsonify, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename


ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("SOLVE_DATABASE", ROOT / "data" / "strathmore_solve.sqlite3"))
APP_ENV = os.environ.get("SOLVE_ENV", "development").lower()
EMAIL_DOMAIN = "@strathmore.edu"
VERIFICATION_LIFETIME = timedelta(hours=24)
RETENTION_REVIEW_DAYS = 365
PROJECT_UNIVERSITY_IDS = {
    "strathmore",
    "usiu-africa",
    "university-of-nairobi",
    "jkuat",
    "daystar",
}

DEFAULT_PROJECTS = [
    {
        "id": "farm-market",
        "shortName": "Invictus",
        "universityId": "strathmore",
        "title": "Help small farms reach local buyers",
        "source": "Community agriculture challenge · Sample",
        "description": "Explore a simple way for farmer groups to share available produce and coordinate reliable collection.",
        "impact": "Reduce wasted produce and improve farmer access to reliable buyers.",
        "skillsRequired": ["Product design", "Mobile", "Research"],
        "stage": "Problem discovery",
        "capacity": 4,
        "members": [
            {"name": "Sample student A", "focus": "User research"},
            {"name": "Sample student B", "focus": "Mobile development"},
        ],
    },
    {
        "id": "access-map",
        "shortName": "Champions",
        "universityId": "strathmore",
        "title": "Make campus routes easier to navigate",
        "source": "Campus services challenge · Sample",
        "description": "Prototype an accessible route guide that helps people plan journeys around campus facilities.",
        "impact": "Help people identify routes and facilities they can use confidently.",
        "skillsRequired": ["Mapping", "Accessibility", "UX"],
        "stage": "Prototype",
        "capacity": 4,
        "members": [
            {"name": "Sample student C", "focus": "Accessibility"},
            {"name": "Sample student D", "focus": "Mapping"},
            {"name": "Sample student E", "focus": "User experience"},
        ],
    },
    {
        "id": "waste-loop",
        "shortName": "Elites",
        "universityId": "strathmore",
        "title": "Improve neighbourhood waste sorting",
        "source": "Circular economy challenge · Sample",
        "description": "Design a practical pilot that helps residents sort recyclable materials and connect with collectors.",
        "impact": "Test a practical local sorting and recovery model.",
        "skillsRequired": ["Sustainability", "Data", "Service design"],
        "stage": "Team formation",
        "capacity": 4,
        "members": [],
    },
]

DEFAULT_SOLUTION_PROPOSALS = [
    {
        "id": "sample-solution-farm-market",
        "projectId": "farm-market",
        "submitter": "Sample student team",
        "title": "Weekly produce pickup plan",
        "description": "A shared weekly order and pickup plan could help farmer groups match harvest volume with nearby buyers.",
    },
    {
        "id": "sample-solution-access-map",
        "projectId": "access-map",
        "submitter": "Sample student team",
        "title": "Accessible campus route finder",
        "description": "A route guide with step-free paths and clear facility details could make campus journeys easier to plan.",
    },
    {
        "id": "sample-solution-waste-loop",
        "projectId": "waste-loop",
        "submitter": "Sample student team",
        "title": "Neighbourhood sorting pilot",
        "description": "A simple collection calendar and sorting guide could help residents separate recyclable materials consistently.",
    },
]

PROJECT_MILESTONE_TITLES = [
    "Agree on goals and roles",
    "Research the problem",
    "Design a solution",
    "Build and test",
    "Present your results",
]
PROJECT_TEMPLATE_SEEDS = [
    {
        "id": "research",
        "name": "Research project",
        "projectType": "Research",
        "milestones": ["Research question", "Literature review", "Methodology", "Fieldwork", "Analysis and report"],
        "tools": ["Research log", "Source library", "Interview and survey notes"],
        "deliverables": ["Research report", "Presentation", "Data appendix"],
    },
    {
        "id": "technology",
        "name": "Technology project",
        "projectType": "Technology",
        "milestones": ["Problem definition", "User research", "Prototype", "Build and test", "Release and handoff"],
        "tools": ["Product backlog", "Prototype links", "Testing log"],
        "deliverables": ["Working prototype", "Source repository", "Technical documentation"],
    },
    {
        "id": "community",
        "name": "Community initiative",
        "projectType": "Community",
        "milestones": ["Community needs", "Partner alignment", "Pilot plan", "Community pilot", "Impact review"],
        "tools": ["Fieldwork notes", "Partner directory", "Impact tracker"],
        "deliverables": ["Community report", "Pilot materials", "Impact summary"],
    },
    {
        "id": "entrepreneurship",
        "name": "Entrepreneurship project",
        "projectType": "Entrepreneurship",
        "milestones": ["Opportunity validation", "Customer discovery", "Business model", "Prototype and test", "Pitch and next steps"],
        "tools": ["Customer interview log", "Business model notes", "Cost tracker"],
        "deliverables": ["Business proposal", "Pitch deck", "Prototype"],
    },
    {
        "id": "creative",
        "name": "Creative project",
        "projectType": "Creative",
        "milestones": ["Creative brief", "Concept development", "Draft or prototype", "Audience feedback", "Final showcase"],
        "tools": ["Reference board", "Critique notes", "Production checklist"],
        "deliverables": ["Final design or artwork", "Process portfolio", "Showcase"],
    },
    {
        "id": "policy-development",
        "name": "Policy and development project",
        "projectType": "Policy and development",
        "milestones": ["Policy question", "Stakeholder mapping", "Evidence review", "Options analysis", "Recommendation and briefing"],
        "tools": ["Stakeholder map", "Evidence matrix", "Consultation notes"],
        "deliverables": ["Policy brief", "Evidence annex", "Presentation"],
    },
    {
        "id": "interdisciplinary",
        "name": "Interdisciplinary project",
        "projectType": "Interdisciplinary",
        "milestones": PROJECT_MILESTONE_TITLES,
        "tools": ["Team task board", "Shared research log", "Decision register"],
        "deliverables": ["Project report", "Demonstration", "Presentation"],
    },
]
DATABASE_SCHEMA_VERSION = 6
ACHIEVEMENT_SEEDS = [
    ("first_steps", "First Steps", "Exploration", "Complete your student profile."),
    ("idea_starter", "Idea Starter", "Exploration", "Submit an idea or opportunity."),
    ("opportunity_explorer", "Opportunity Explorer", "Exploration", "Join an opportunity with an approved application."),
    ("curious_mind", "Curious Mind", "Exploration", "Contribute a research entry to a project."),
    ("team_player", "Team Player", "Collaboration", "Become an approved member of a project team."),
    ("connector", "Connector", "Collaboration", "Help a new teammate join a project."),
    ("knowledge_sharer", "Knowledge Sharer", "Collaboration", "Share a research source with a project team."),
    ("collaborator", "Collaborator", "Collaboration", "Receive faculty verification for a collaboration contribution."),
    ("task_master", "Task Master", "Execution", "Complete an assigned project task."),
    ("deadline_champion", "Deadline Champion", "Execution", "Complete an assigned task by its deadline."),
    ("project_builder", "Project Builder", "Execution", "Submit milestone evidence approved by faculty."),
    ("project_finisher", "Project Finisher", "Execution", "Contribute to an academically approved completed project."),
    ("community_contributor", "Community Contributor", "Impact", "Contribute to a completed community project."),
    ("impact_maker", "Impact Maker", "Impact", "Complete a project handoff or internal completion."),
    ("research_excellence", "Research Excellence", "Impact", "Have a final research deliverable approved by faculty."),
    ("problem_solver", "Problem Solver", "Impact", "Have a project solution accepted by its partner."),
    ("team_leader", "Team Leader", "Leadership", "Receive faculty verification for team leadership."),
    ("mentor", "Mentor", "Leadership", "Receive faculty verification for mentoring."),
    ("initiative_leader", "Initiative Leader", "Leadership", "Receive faculty verification for leading an initiative."),
]
DEFAULT_EVALUATION_CRITERIA = [
    {"id": "objectives", "label": "Project objectives", "maxScore": 5},
    {"id": "research", "label": "Research quality", "maxScore": 5},
    {"id": "implementation", "label": "Implementation", "maxScore": 5},
    {"id": "originality", "label": "Creativity and originality", "maxScore": 5},
    {"id": "usefulness", "label": "Practical usefulness", "maxScore": 5},
    {"id": "collaboration", "label": "Team collaboration", "maxScore": 5},
    {"id": "impact", "label": "Evidence of impact", "maxScore": 5},
    {"id": "deliverables", "label": "Final deliverables", "maxScore": 5},
    {"id": "documentation", "label": "Documentation quality", "maxScore": 5},
]
MAX_PROJECT_DOCUMENT_SIZE = 10 * 1024 * 1024
MAX_PROJECT_STORAGE_SIZE = 100 * 1024 * 1024
PROJECT_DOCUMENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}

SUBMISSION_CATEGORIES = {
    "Ideas and concepts",
    "Problems and challenges",
    "Research proposals",
    "Community initiatives",
    "Entrepreneurship and business ideas",
    "Technology and software projects",
    "Academic projects",
    "Policy and social development proposals",
    "Environmental and sustainability initiatives",
    "Creative and cultural projects",
    "Existing projects seeking collaborators",
    "Partner-sponsored challenges",
    "Other",
}


def utc_now():
    return datetime.now(timezone.utc)


def utc_text(value=None):
    return (value or utc_now()).isoformat()


def ensure_project_milestones(connection, project_id):
    connection.executemany(
        """
        INSERT OR IGNORE INTO project_milestones (project_id, title, position)
        VALUES (?, ?, ?)
        """,
        [
            (project_id, title, position)
            for position, title in enumerate(PROJECT_MILESTONE_TITLES, start=1)
        ],
    )


def template_key_for_opportunity_type(opportunity_type):
    normalized = str(opportunity_type or "").lower()
    if "research" in normalized:
        return "research"
    if "technology" in normalized or "software" in normalized:
        return "technology"
    if "community" in normalized:
        return "community"
    if "entrepreneur" in normalized or "business" in normalized:
        return "entrepreneurship"
    if "creative" in normalized or "cultural" in normalized:
        return "creative"
    if "policy" in normalized or "development" in normalized:
        return "policy-development"
    return "interdisciplinary"


def apply_project_template_milestones(connection, project_id, template_key):
    template = connection.execute(
        "SELECT milestones_json FROM project_templates WHERE id = ?",
        (template_key,),
    ).fetchone()
    if template is None:
        return False
    milestones = connection.execute(
        "SELECT status, review_status FROM project_milestones WHERE project_id = ?",
        (project_id,),
    ).fetchall()
    if any(row[0] != "Not started" or row[1] != "None" for row in milestones):
        return False
    if connection.execute(
        "SELECT 1 FROM project_milestone_evidence WHERE project_id = ? LIMIT 1",
        (project_id,),
    ).fetchone():
        return False
    titles = json.loads(template["milestones_json"])
    if not titles:
        return False
    connection.execute("DELETE FROM project_milestones WHERE project_id = ?", (project_id,))
    connection.executemany(
        """
        INSERT INTO project_milestones (project_id, title, position, status)
        VALUES (?, ?, ?, 'Not started')
        """,
        [(project_id, title, index) for index, title in enumerate(titles, 1)],
    )
    return True


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def normalize_email(value):
    return str(value or "").strip().lower()


def is_strathmore_email(value):
    email = normalize_email(value)
    if email.count("@") != 1 or len(email) > 254:
        return False
    local, domain = email.rsplit("@", 1)
    return bool(local) and domain == EMAIL_DOMAIN[1:]


def parse_skills(value):
    if isinstance(value, list):
        raw_skills = value
    else:
        raw_skills = str(value or "").split(",")
    skills = []
    seen = set()
    for raw in raw_skills:
        skill = str(raw).strip()
        key = skill.casefold()
        if skill and key not in seen:
            if len(skill) > 80:
                raise ValueError("Each skill must be 80 characters or fewer.")
            skills.append(skill)
            seen.add(key)
    if len(skills) > 20:
        raise ValueError("Enter no more than 20 skills.")
    return skills


def submission_payload(data):
    fields = {
        "title": str(data.get("title", "")).strip(),
        "category": str(data.get("category", "")).strip(),
        "category_detail": str(data.get("categoryDetail", "")).strip(),
        "discipline": str(data.get("discipline", "")).strip(),
        "description": str(data.get("description", "")).strip(),
        "problem": str(data.get("problem", "")).strip(),
        "proposed_approach": str(data.get("proposedApproach", "")).strip(),
        "expected_outcomes": str(data.get("expectedOutcomes", "")).strip(),
        "beneficiaries": str(data.get("beneficiaries", "")).strip(),
        "preferred_collaborators": str(data.get("preferredCollaborators", "")).strip(),
        "duration_estimate": str(data.get("durationEstimate", "")).strip(),
        "resources_required": str(data.get("resourcesRequired", "")).strip(),
        "budget_estimate": str(data.get("budgetEstimate", "")).strip(),
        "visibility": str(data.get("visibility", "Private")).strip(),
    }
    limits = {
        "title": 140,
        "category_detail": 100,
        "discipline": 120,
        "description": 3000,
        "problem": 2000,
        "proposed_approach": 2000,
        "expected_outcomes": 1500,
        "beneficiaries": 1000,
        "preferred_collaborators": 500,
        "duration_estimate": 100,
        "resources_required": 1000,
        "budget_estimate": 100,
    }
    if not 3 <= len(fields["title"]) <= limits["title"]:
        raise ValueError("Add a title between 3 and 140 characters.")
    if fields["category"] not in SUBMISSION_CATEGORIES:
        raise ValueError("Choose a valid submission category.")
    if fields["category"] == "Other" and not fields["category_detail"]:
        raise ValueError("Describe the category you selected as Other.")
    if not 10 <= len(fields["description"]) <= limits["description"]:
        raise ValueError("Add a description between 10 and 3,000 characters.")
    for field, limit in limits.items():
        if len(fields[field]) > limit:
            raise ValueError(f"{field.replace('_', ' ').capitalize()} must be {limit} characters or fewer.")
    if fields["visibility"] not in {"Private", "University"}:
        raise ValueError("Choose Private or University visibility.")
    fields["skills"] = parse_skills(data.get("skills"))
    return fields


def database_schema_version(connection):
    table_exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    if not table_exists:
        return 0
    row = connection.execute(
        "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
    ).fetchone()
    return row[0]


def backup_database(path):
    path = Path(path)
    backup_dir = path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().strftime("%Y%m%dT%H%M%S%fZ")
    destination = backup_dir / (path.stem + ".pre-migration-" + stamp + path.suffix)
    if destination.exists():
        raise FileExistsError("Refusing to overwrite an existing database backup.")
    try:
        with closing(sqlite3.connect(str(path))) as source, closing(
            sqlite3.connect(str(destination))
        ) as backup:
            source.backup(backup)
            backup.commit()
        with closing(sqlite3.connect(str(destination))) as verification:
            integrity = verification.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise sqlite3.DatabaseError(
                    "Database backup integrity check failed: " + integrity
                )
    except (OSError, sqlite3.Error):
        if destination.exists():
            destination.unlink()
        raise
    return destination


def database_state(path):
    path = Path(path)
    if not path.exists() or path.stat().st_size == 0:
        return 0, False
    with closing(sqlite3.connect(str(path))) as connection:
        tables = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%' LIMIT 1"
        ).fetchone()
        return database_schema_version(connection), tables is not None


def init_database(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    schema_version, has_tables = database_state(path)
    if schema_version > DATABASE_SCHEMA_VERSION:
        raise RuntimeError(
            "Database schema is newer than this application supports."
        )
    if has_tables and schema_version < DATABASE_SCHEMA_VERSION:
        backup_path = backup_database(path)
        app.logger.info("Created database backup before migration: %s", backup_path)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        applied_schema_version = database_schema_version(connection)
        if applied_schema_version > DATABASE_SCHEMA_VERSION:
            raise RuntimeError(
                "Database schema is newer than this application supports."
            )
        schema_script = (
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                admission_number TEXT NOT NULL,
                faculty TEXT NOT NULL,
                programme TEXT NOT NULL,
                skills_json TEXT NOT NULL,
                email_verified INTEGER NOT NULL DEFAULT 0,
                verification_token_hash TEXT,
                verification_expires_at TEXT,
                password_reset_token_hash TEXT,
                password_reset_expires_at TEXT,
                consent_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_activity_at TEXT NOT NULL,
                session_version INTEGER NOT NULL DEFAULT 0,
                retention_review_at TEXT
            );
            CREATE TABLE IF NOT EXISTS user_roles (
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK (role IN ('faculty', 'partner', 'coordinator')),
                PRIMARY KEY (user_id, role)
            );
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                short_name TEXT NOT NULL DEFAULT '',
                university_id TEXT NOT NULL DEFAULT 'strathmore',
                owner_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                title TEXT NOT NULL,
                source TEXT NOT NULL,
                description TEXT NOT NULL,
                impact TEXT NOT NULL,
                skills_required_json TEXT NOT NULL,
                stage TEXT NOT NULL,
                capacity INTEGER NOT NULL CHECK (capacity BETWEEN 2 AND 8),
                members_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                completed_at TEXT,
                submission_status TEXT NOT NULL DEFAULT 'Published',
                published_at TEXT,
                project_status TEXT NOT NULL DEFAULT 'Active',
                completion_requested_at TEXT,
                completion_note TEXT,
                faculty_feedback TEXT,
                terminated_at TEXT,
                terminated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                coordinator_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL
            );
            CREATE TABLE IF NOT EXISTS applications (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                skills_json TEXT NOT NULL,
                motivation TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('Pending', 'Approved', 'Not selected')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                reviewed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                UNIQUE(user_id, project_id)
            );
            CREATE INDEX IF NOT EXISTS applications_project_status
                ON applications(project_id, status);
            CREATE TABLE IF NOT EXISTS solutions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                sample_submitter TEXT,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('Pending', 'Accepted', 'Declined')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(user_id, project_id)
            );
            CREATE INDEX IF NOT EXISTS solutions_project_status
                ON solutions(project_id, status);
            CREATE TABLE IF NOT EXISTS project_milestones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                position INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'Not started'
                    CHECK (status IN ('Not started', 'In progress', 'Completed')),
                review_status TEXT NOT NULL DEFAULT 'None'
                    CHECK (review_status IN ('None', 'Pending', 'Approved', 'Changes requested')),
                review_note TEXT,
                review_requested_at TEXT,
                reviewed_at TEXT,
                reviewed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                UNIQUE(project_id, position)
            );
            CREATE INDEX IF NOT EXISTS project_milestones_review
                ON project_milestones(project_id, review_status);
            CREATE TABLE IF NOT EXISTS submissions (
                id TEXT PRIMARY KEY,
                submitter_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                submitter_role TEXT NOT NULL
                    CHECK (submitter_role IN ('student', 'faculty', 'partner', 'coordinator')),
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                category_detail TEXT NOT NULL DEFAULT '',
                discipline TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL,
                problem TEXT NOT NULL DEFAULT '',
                proposed_approach TEXT NOT NULL DEFAULT '',
                expected_outcomes TEXT NOT NULL DEFAULT '',
                beneficiaries TEXT NOT NULL DEFAULT '',
                skills_json TEXT NOT NULL DEFAULT '[]',
                preferred_collaborators TEXT NOT NULL DEFAULT '',
                duration_estimate TEXT NOT NULL DEFAULT '',
                resources_required TEXT NOT NULL DEFAULT '',
                budget_estimate TEXT NOT NULL DEFAULT '',
                visibility TEXT NOT NULL DEFAULT 'Private'
                    CHECK (visibility IN ('Private', 'University')),
                status TEXT NOT NULL DEFAULT 'Submitted'
                    CHECK (status IN ('Submitted', 'Needs information', 'Approved', 'Declined', 'Converted')),
                review_note TEXT,
                reviewed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                reviewed_at TEXT,
                converted_project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS submissions_status_created
                ON submissions(status, created_at DESC);
            CREATE INDEX IF NOT EXISTS submissions_visibility_status
                ON submissions(visibility, status);
            CREATE TABLE IF NOT EXISTS idea_interests (
                submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                PRIMARY KEY (submission_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS idea_bookmarks (
                submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                PRIMARY KEY (submission_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS idea_comments (
                id TEXT PRIMARY KEY,
                submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idea_comments_submission_created
                ON idea_comments(submission_id, created_at);
            """
        )
        for statement in schema_script.split(";"):
            if statement.strip():
                connection.execute(statement)
        project_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(projects)")
        }
        if "short_name" not in project_columns:
            connection.execute(
                "ALTER TABLE projects ADD COLUMN short_name TEXT NOT NULL DEFAULT ''"
            )
        if "university_id" not in project_columns:
            connection.execute(
                "ALTER TABLE projects ADD COLUMN university_id TEXT NOT NULL DEFAULT 'strathmore'"
            )
        if "owner_user_id" not in project_columns:
            connection.execute(
                "ALTER TABLE projects ADD COLUMN owner_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL"
            )
        if "submission_status" not in project_columns:
            connection.execute(
                "ALTER TABLE projects ADD COLUMN submission_status TEXT NOT NULL DEFAULT 'Published'"
            )
        if "published_at" not in project_columns:
            connection.execute(
                "ALTER TABLE projects ADD COLUMN published_at TEXT"
            )
        project_migrations = {
            "project_status": "TEXT NOT NULL DEFAULT 'Active'",
            "completion_requested_at": "TEXT",
            "completion_note": "TEXT",
            "faculty_feedback": "TEXT",
            "terminated_at": "TEXT",
            "terminated_by_user_id": "INTEGER REFERENCES users(id) ON DELETE SET NULL",
            "coordinator_user_id": "INTEGER REFERENCES users(id) ON DELETE SET NULL",
        }
        for column, definition in project_migrations.items():
            if column not in project_columns:
                connection.execute(
                    f"ALTER TABLE projects ADD COLUMN {column} {definition}"
                )
        application_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(applications)")
        }
        if "reviewed_by_user_id" not in application_columns:
            connection.execute(
                "ALTER TABLE applications ADD COLUMN reviewed_by_user_id "
                "INTEGER REFERENCES users(id) ON DELETE SET NULL"
            )
        connection.execute(
            "UPDATE projects SET submission_status = 'Published' "
            "WHERE submission_status IS NULL OR submission_status = ''"
        )
        connection.execute(
            "UPDATE projects SET published_at = created_at "
            "WHERE submission_status = 'Published' AND published_at IS NULL"
        )
        connection.execute(
            "UPDATE projects SET project_status = 'Completed' "
            "WHERE completed_at IS NOT NULL AND project_status = 'Active'"
        )
        for project in DEFAULT_PROJECTS:
            connection.execute(
                """
                INSERT OR IGNORE INTO projects
                (id, short_name, university_id, title, source, description, impact, skills_required_json, stage, capacity, members_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project["id"],
                    project["shortName"],
                    project["universityId"],
                    project["title"],
                    project["source"],
                    project["description"],
                    project["impact"],
                    json.dumps(project["skillsRequired"]),
                    project["stage"],
                    project["capacity"],
                    json.dumps(project["members"]),
                    utc_text(),
                ),
            )
            connection.execute(
                """
                UPDATE projects SET short_name = ?
                WHERE id = ? AND short_name = ''
                """,
                (project["shortName"], project["id"]),
            )
        connection.execute("UPDATE projects SET short_name = title WHERE short_name = ''")
        for row in connection.execute(
            "SELECT DISTINCT project_id FROM applications WHERE status = 'Approved'"
        ).fetchall():
            ensure_project_milestones(connection, row[0])
        for proposal in DEFAULT_SOLUTION_PROPOSALS:
            connection.execute(
                """
                INSERT OR IGNORE INTO solutions
                (id, project_id, user_id, sample_submitter, title, description, status, created_at, updated_at)
                VALUES (?, ?, NULL, ?, ?, ?, 'Pending', ?, ?)
                """,
                (
                    proposal["id"],
                    proposal["projectId"],
                    proposal["submitter"],
                    proposal["title"],
                    proposal["description"],
                    utc_text(),
                    utc_text(),
                ),
            )
        partner_users = connection.execute(
            "SELECT user_id FROM user_roles WHERE role = 'partner'"
        ).fetchall()
        if len(partner_users) == 1:
            sample_project_ids = [project["id"] for project in DEFAULT_PROJECTS]
            placeholders = ", ".join("?" for _ in sample_project_ids)
            connection.execute(
                "UPDATE projects SET owner_user_id = ? "
                "WHERE id IN (" + placeholders + ") AND owner_user_id IS NULL",
                (partner_users[0][0], *sample_project_ids),
            )
        if applied_schema_version < 1:
            connection.execute(
                """
                INSERT INTO schema_migrations (version, name, applied_at)
                VALUES (1, 'baseline connected workflow schema', ?)
                """,
                (utc_text(),),
            )
            applied_schema_version = 1
        if applied_schema_version < 2:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS idea_collaboration_requests (
                    id TEXT PRIMARY KEY,
                    submission_id TEXT NOT NULL
                        REFERENCES submissions(id) ON DELETE CASCADE,
                    requester_user_id INTEGER NOT NULL
                        REFERENCES users(id) ON DELETE CASCADE,
                    message TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'Pending'
                        CHECK (status IN ('Pending', 'Accepted', 'Declined')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (submission_id, requester_user_id)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idea_collaboration_submission_status
                ON idea_collaboration_requests(submission_id, status, created_at)
                """
            )
            connection.execute(
                """
                INSERT INTO schema_migrations (version, name, applied_at)
                VALUES (2, 'idea wall collaboration requests', ?)
                """,
                (utc_text(),),
            )
            applied_schema_version = 2
        if applied_schema_version < 3:
            project_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(projects)")
            }
            project_fields = {
                "opportunity_type": "TEXT NOT NULL DEFAULT 'Academic projects'",
                "problem": "TEXT NOT NULL DEFAULT ''",
                "objectives": "TEXT NOT NULL DEFAULT ''",
                "expected_outcomes": "TEXT NOT NULL DEFAULT ''",
                "eligibility": "TEXT NOT NULL DEFAULT ''",
                "duration_estimate": "TEXT NOT NULL DEFAULT ''",
                "resources_required": "TEXT NOT NULL DEFAULT ''",
                "application_deadline": "TEXT",
                "roles_available_json": "TEXT NOT NULL DEFAULT '[]'",
            }
            for column, definition in project_fields.items():
                if column not in project_columns:
                    connection.execute(
                        f"ALTER TABLE projects ADD COLUMN {column} {definition}"
                    )

            comment_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(idea_comments)")
            }
            if "parent_comment_id" not in comment_columns:
                connection.execute(
                    "ALTER TABLE idea_comments ADD COLUMN parent_comment_id TEXT "
                    "REFERENCES idea_comments(id) ON DELETE CASCADE"
                )

            for statement in (
                """
                CREATE TABLE IF NOT EXISTS idea_reactions (
                    submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    reaction TEXT NOT NULL DEFAULT 'Support' CHECK (reaction = 'Support'),
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (submission_id, user_id, reaction)
                );
                CREATE TABLE IF NOT EXISTS project_interests (
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (project_id, user_id)
                );
                CREATE TABLE IF NOT EXISTS project_bookmarks (
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (project_id, user_id)
                );
                CREATE TABLE IF NOT EXISTS project_reactions (
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    reaction TEXT NOT NULL DEFAULT 'Support' CHECK (reaction = 'Support'),
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (project_id, user_id, reaction)
                );
                CREATE TABLE IF NOT EXISTS project_collaboration_requests (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    requester_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    message TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'Pending'
                        CHECK (status IN ('Pending', 'Accepted', 'Declined')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (project_id, requester_user_id)
                );
                CREATE INDEX IF NOT EXISTS project_collaboration_status
                    ON project_collaboration_requests(project_id, status, created_at);
                CREATE TABLE IF NOT EXISTS opportunity_shares (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    target_type TEXT NOT NULL CHECK (target_type IN ('idea', 'project')),
                    target_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS opportunity_shares_target
                    ON opportunity_shares(target_type, target_id, created_at);
                CREATE TABLE IF NOT EXISTS notifications (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    kind TEXT NOT NULL,
                    resource_type TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    message TEXT NOT NULL,
                    read_at TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS notifications_user_created
                    ON notifications(user_id, read_at, created_at DESC);
                """.split(";")
            ):
                if statement.strip():
                    connection.execute(statement)
            connection.execute(
                """
                UPDATE projects SET
                    opportunity_type = COALESCE((
                        SELECT category FROM submissions
                        WHERE submissions.converted_project_id = projects.id
                    ), opportunity_type),
                    problem = COALESCE((
                        SELECT problem FROM submissions
                        WHERE submissions.converted_project_id = projects.id
                    ), problem),
                    objectives = COALESCE((
                        SELECT proposed_approach FROM submissions
                        WHERE submissions.converted_project_id = projects.id
                    ), objectives),
                    expected_outcomes = COALESCE((
                        SELECT expected_outcomes FROM submissions
                        WHERE submissions.converted_project_id = projects.id
                    ), expected_outcomes),
                    duration_estimate = COALESCE((
                        SELECT duration_estimate FROM submissions
                        WHERE submissions.converted_project_id = projects.id
                    ), duration_estimate),
                    resources_required = COALESCE((
                        SELECT resources_required FROM submissions
                        WHERE submissions.converted_project_id = projects.id
                    ), resources_required)
                WHERE EXISTS (
                    SELECT 1 FROM submissions
                    WHERE submissions.converted_project_id = projects.id
                )
                """
            )
            connection.execute(
                """
                INSERT INTO schema_migrations (version, name, applied_at)
                VALUES (3, 'opportunity discovery and collaboration', ?)
                """,
                (utc_text(),),
            )
            applied_schema_version = 3
        if applied_schema_version < 4:
            project_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(projects)")
            }
            for column, definition in (
                ("template_key", "TEXT NOT NULL DEFAULT 'interdisciplinary'"),
                ("start_date", "TEXT"),
                ("end_date", "TEXT"),
            ):
                if column not in project_columns:
                    connection.execute(
                        f"ALTER TABLE projects ADD COLUMN {column} {definition}"
                    )

            statements = (
                """
                CREATE TABLE IF NOT EXISTS project_activity (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    event_type TEXT NOT NULL,
                    resource_type TEXT,
                    resource_id TEXT,
                    summary TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_activity_recent
                    ON project_activity(project_id, created_at DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_tasks (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'Backlog'
                        CHECK (status IN ('Backlog', 'To Do', 'In Progress', 'Under Review', 'Completed')),
                    priority TEXT NOT NULL DEFAULT 'Normal'
                        CHECK (priority IN ('Low', 'Normal', 'High', 'Urgent')),
                    assignee_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    deadline TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_tasks_board
                    ON project_tasks(project_id, status, deadline)
                """,
                """
                CREATE INDEX IF NOT EXISTS project_tasks_assignee
                    ON project_tasks(project_id, assignee_user_id, priority)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_task_comments (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL REFERENCES project_tasks(id) ON DELETE CASCADE,
                    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    parent_comment_id TEXT REFERENCES project_task_comments(id) ON DELETE CASCADE,
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_task_comments_recent
                    ON project_task_comments(task_id, created_at)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_discussion_posts (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    parent_post_id TEXT REFERENCES project_discussion_posts(id) ON DELETE CASCADE,
                    post_type TEXT NOT NULL
                        CHECK (post_type IN ('discussion', 'announcement', 'decision', 'meeting_note', 'comment')),
                    title TEXT NOT NULL DEFAULT '',
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_discussions_recent
                    ON project_discussion_posts(project_id, created_at DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_document_folders (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    parent_folder_id TEXT REFERENCES project_document_folders(id) ON DELETE SET NULL,
                    name TEXT NOT NULL,
                    created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_document_folders_project
                    ON project_document_folders(project_id, parent_folder_id, name)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_documents (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    folder_id TEXT REFERENCES project_document_folders(id) ON DELETE SET NULL,
                    task_id TEXT REFERENCES project_tasks(id) ON DELETE SET NULL,
                    milestone_id INTEGER REFERENCES project_milestones(id) ON DELETE SET NULL,
                    original_name TEXT NOT NULL,
                    storage_key TEXT NOT NULL UNIQUE,
                    content_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
                    description TEXT NOT NULL DEFAULT '',
                    uploaded_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_documents_project
                    ON project_documents(project_id, folder_id, created_at DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_research_entries (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    entry_type TEXT NOT NULL
                        CHECK (entry_type IN ('question', 'finding', 'note', 'source', 'interview', 'survey', 'fieldwork', 'bibliography')),
                    title TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '',
                    authors TEXT NOT NULL DEFAULT '',
                    publication_year TEXT NOT NULL DEFAULT '',
                    publisher TEXT NOT NULL DEFAULT '',
                    doi TEXT NOT NULL DEFAULT '',
                    created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_research_entries_recent
                    ON project_research_entries(project_id, entry_type, created_at DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_brainstorm_ideas (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'Unsorted',
                    is_promising INTEGER NOT NULL DEFAULT 0 CHECK (is_promising IN (0, 1)),
                    converted_task_id TEXT REFERENCES project_tasks(id) ON DELETE SET NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_brainstorm_ideas_project
                    ON project_brainstorm_ideas(project_id, category, is_promising)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_brainstorm_votes (
                    idea_id TEXT NOT NULL REFERENCES project_brainstorm_ideas(id) ON DELETE CASCADE,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (idea_id, user_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS project_brainstorm_comments (
                    id TEXT PRIMARY KEY,
                    idea_id TEXT NOT NULL REFERENCES project_brainstorm_ideas(id) ON DELETE CASCADE,
                    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    parent_comment_id TEXT REFERENCES project_brainstorm_comments(id) ON DELETE CASCADE,
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS project_budget_settings (
                    project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                    currency TEXT NOT NULL DEFAULT 'KES',
                    estimated_amount_minor INTEGER NOT NULL DEFAULT 0
                        CHECK (estimated_amount_minor >= 0),
                    updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    updated_at TEXT NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS project_budget_entries (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    entry_type TEXT NOT NULL CHECK (entry_type IN ('estimate', 'expense')),
                    category TEXT NOT NULL,
                    description TEXT NOT NULL,
                    amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
                    currency TEXT NOT NULL DEFAULT 'KES',
                    funding_source TEXT NOT NULL DEFAULT '',
                    contributor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    expense_date TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_budget_entries_date
                    ON project_budget_entries(project_id, entry_type, expense_date DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_meetings (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    agenda TEXT NOT NULL DEFAULT '',
                    scheduled_at TEXT NOT NULL,
                    attendee_ids_json TEXT NOT NULL DEFAULT '[]',
                    minutes TEXT NOT NULL DEFAULT '',
                    decisions TEXT NOT NULL DEFAULT '',
                    organizer_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_meetings_schedule
                    ON project_meetings(project_id, scheduled_at)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_meeting_actions (
                    meeting_id TEXT NOT NULL REFERENCES project_meetings(id) ON DELETE CASCADE,
                    task_id TEXT NOT NULL REFERENCES project_tasks(id) ON DELETE CASCADE,
                    PRIMARY KEY (meeting_id, task_id)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS project_milestone_evidence (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    milestone_id INTEGER NOT NULL REFERENCES project_milestones(id) ON DELETE CASCADE,
                    document_id TEXT REFERENCES project_documents(id) ON DELETE SET NULL,
                    revision INTEGER NOT NULL CHECK (revision > 0),
                    evidence TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'Pending'
                        CHECK (status IN ('Pending', 'Approved', 'Changes requested')),
                    feedback TEXT NOT NULL DEFAULT '',
                    submitted_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    submitted_at TEXT NOT NULL,
                    reviewed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    reviewed_at TEXT,
                    UNIQUE (milestone_id, revision)
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_milestone_evidence_recent
                    ON project_milestone_evidence(project_id, milestone_id, revision DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_deliverables (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    document_id TEXT REFERENCES project_documents(id) ON DELETE SET NULL,
                    deliverable_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    is_final INTEGER NOT NULL DEFAULT 0 CHECK (is_final IN (0, 1)),
                    status TEXT NOT NULL DEFAULT 'Submitted'
                        CHECK (status IN ('Submitted', 'Approved', 'Changes requested')),
                    feedback TEXT NOT NULL DEFAULT '',
                    submitted_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    submitted_at TEXT NOT NULL,
                    reviewed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    reviewed_at TEXT
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_deliverables_recent
                    ON project_deliverables(project_id, submitted_at DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_templates (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    project_type TEXT NOT NULL,
                    milestones_json TEXT NOT NULL,
                    tools_json TEXT NOT NULL,
                    deliverables_json TEXT NOT NULL,
                    updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    updated_at TEXT NOT NULL
                )
                """,
            )
            for statement in statements:
                connection.execute(statement)

            connection.executemany(
                """
                INSERT OR IGNORE INTO project_templates (
                    id, name, project_type, milestones_json, tools_json,
                    deliverables_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        template["id"],
                        template["name"],
                        template["projectType"],
                        json.dumps(template["milestones"]),
                        json.dumps(template["tools"]),
                        json.dumps(template["deliverables"]),
                        utc_text(),
                    )
                    for template in PROJECT_TEMPLATE_SEEDS
                ],
            )
            for project in connection.execute(
                "SELECT id, opportunity_type FROM projects"
            ).fetchall():
                project_id, raw_opportunity_type = project
                opportunity_type = raw_opportunity_type.lower()
                if "research" in opportunity_type:
                    template_key = "research"
                elif "technology" in opportunity_type or "software" in opportunity_type:
                    template_key = "technology"
                elif "community" in opportunity_type:
                    template_key = "community"
                elif "entrepreneur" in opportunity_type or "business" in opportunity_type:
                    template_key = "entrepreneurship"
                elif "creative" in opportunity_type or "cultural" in opportunity_type:
                    template_key = "creative"
                elif "policy" in opportunity_type or "development" in opportunity_type:
                    template_key = "policy-development"
                else:
                    template_key = "interdisciplinary"
                connection.execute(
                    "UPDATE projects SET template_key = ? WHERE id = ?",
                    (template_key, project_id),
                )

            connection.execute(
                """
                INSERT INTO schema_migrations (version, name, applied_at)
                VALUES (4, 'project launchpad collaboration workspace', ?)
                """,
                (utc_text(),),
            )
            applied_schema_version = 4
        if applied_schema_version < 5:
            project_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(projects)")
            }
            for column, definition in (
                ("discipline", "TEXT NOT NULL DEFAULT ''"),
                ("submission_feedback", "TEXT NOT NULL DEFAULT ''"),
                ("submission_reviewed_by_user_id", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
                ("submission_reviewed_at", "TEXT"),
            ):
                if column not in project_columns:
                    connection.execute(
                        f"ALTER TABLE projects ADD COLUMN {column} {definition}"
                    )

            statements = (
                """
                CREATE TABLE IF NOT EXISTS project_supervisors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    faculty_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    assigned_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    assigned_at TEXT NOT NULL,
                    removed_at TEXT
                )
                """,
                """
                CREATE UNIQUE INDEX IF NOT EXISTS project_supervisors_active
                    ON project_supervisors(project_id, faculty_user_id)
                    WHERE removed_at IS NULL
                """,
                """
                CREATE INDEX IF NOT EXISTS project_supervisors_faculty
                    ON project_supervisors(faculty_user_id, removed_at, project_id)
                """,
                """
                CREATE TABLE IF NOT EXISTS supervision_logs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    supervisor_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    log_type TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    recommendations TEXT NOT NULL DEFAULT '',
                    required_actions TEXT NOT NULL DEFAULT '',
                    meeting_date TEXT,
                    follow_up_date TEXT,
                    partner_visible INTEGER NOT NULL DEFAULT 0 CHECK (partner_visible IN (0, 1)),
                    is_private INTEGER NOT NULL DEFAULT 0 CHECK (is_private IN (0, 1)),
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS supervision_logs_project_recent
                    ON supervision_logs(project_id, created_at DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_evaluation_rubrics (
                    project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                    criteria_json TEXT NOT NULL,
                    updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    updated_at TEXT NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS final_evaluations (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    revision INTEGER NOT NULL CHECK (revision > 0),
                    faculty_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    decision TEXT NOT NULL CHECK (
                        decision IN ('Approved', 'Revision required', 'Rejected')
                    ),
                    rubric_json TEXT NOT NULL,
                    feedback TEXT NOT NULL,
                    reasons TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    UNIQUE(project_id, revision)
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS final_evaluations_project_recent
                    ON final_evaluations(project_id, revision DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_handoffs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    evaluation_id TEXT NOT NULL UNIQUE REFERENCES final_evaluations(id) ON DELETE RESTRICT,
                    status TEXT NOT NULL CHECK (
                        status IN ('Awaiting partner', 'Completed', 'Internal completed')
                    ),
                    handoff_date TEXT NOT NULL,
                    approved_deliverables_json TEXT NOT NULL,
                    handoff_notes TEXT NOT NULL DEFAULT '',
                    partner_acknowledgement TEXT NOT NULL DEFAULT '',
                    partner_acknowledged_at TEXT,
                    completed_at TEXT,
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_handoffs_project_recent
                    ON project_handoffs(project_id, created_at DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS partner_feedback (
                    id TEXT PRIMARY KEY,
                    handoff_id TEXT NOT NULL REFERENCES project_handoffs(id) ON DELETE CASCADE,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    partner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    deliverable_id TEXT REFERENCES project_deliverables(id) ON DELETE SET NULL,
                    scores_json TEXT NOT NULL,
                    comments TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS partner_feedback_project_recent
                    ON partner_feedback(project_id, created_at DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_escalations (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    reporter_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    category TEXT NOT NULL,
                    details TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'Open'
                        CHECK (status IN ('Open', 'Resolved')),
                    resolution_note TEXT NOT NULL DEFAULT '',
                    resolved_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    resolved_at TEXT,
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS project_escalations_open
                    ON project_escalations(project_id, status, created_at DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS project_deliverable_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    deliverable_id TEXT NOT NULL,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    revision INTEGER NOT NULL,
                    document_id TEXT REFERENCES project_documents(id) ON DELETE SET NULL,
                    deliverable_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    is_final INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    feedback TEXT NOT NULL,
                    submitted_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    submitted_at TEXT NOT NULL,
                    reviewed_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    reviewed_at TEXT,
                    recorded_at TEXT NOT NULL,
                    UNIQUE(deliverable_id, revision)
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS partner_submission_documents (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    original_name TEXT NOT NULL,
                    storage_key TEXT NOT NULL UNIQUE,
                    content_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS partner_submission_documents_project
                    ON partner_submission_documents(project_id, created_at)
                """,
                """
                CREATE TABLE IF NOT EXISTS partner_project_messages (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    sender_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS partner_project_messages_recent
                    ON partner_project_messages(project_id, created_at)
                """,
                """
                CREATE TABLE IF NOT EXISTS partner_submission_status_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    status TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    created_at TEXT NOT NULL
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS partner_submission_history_recent
                    ON partner_submission_status_history(project_id, created_at)
                """,
            )
            for statement in statements:
                connection.execute(statement)

            connection.execute(
                """
                INSERT INTO schema_migrations (version, name, applied_at)
                VALUES (5, 'faculty supervision and partner handoff', ?)
                """,
                (utc_text(),),
            )
            applied_schema_version = 5
        if applied_schema_version < 6:
            deliverable_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(project_deliverables)")
            }
            if "portfolio_shareable" not in deliverable_columns:
                connection.execute(
                    "ALTER TABLE project_deliverables ADD COLUMN portfolio_shareable "
                    "INTEGER NOT NULL DEFAULT 0 CHECK (portfolio_shareable IN (0, 1))"
                )
            task_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(project_tasks)")
            }
            if "completed_by_user_id" not in task_columns:
                connection.execute(
                    "ALTER TABLE project_tasks ADD COLUMN completed_by_user_id "
                    "INTEGER REFERENCES users(id) ON DELETE SET NULL"
                )
            for statement in (
                """
                CREATE TABLE IF NOT EXISTS student_profiles (
                    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    bio TEXT NOT NULL DEFAULT '',
                    academic_interests_json TEXT NOT NULL DEFAULT '[]',
                    areas_of_interest_json TEXT NOT NULL DEFAULT '[]',
                    languages_json TEXT NOT NULL DEFAULT '[]',
                    career_interests_json TEXT NOT NULL DEFAULT '[]',
                    preferred_categories_json TEXT NOT NULL DEFAULT '[]',
                    research_interests_json TEXT NOT NULL DEFAULT '[]',
                    collaboration_preferences_json TEXT NOT NULL DEFAULT '[]',
                    skills_to_develop_json TEXT NOT NULL DEFAULT '[]',
                    profile_image_key TEXT,
                    profile_image_name TEXT,
                    profile_image_type TEXT,
                    portfolio_visibility TEXT NOT NULL DEFAULT 'Private'
                        CHECK (portfolio_visibility IN ('Private', 'University', 'Public')),
                    public_token TEXT UNIQUE,
                    recognition_opt_out INTEGER NOT NULL DEFAULT 0
                        CHECK (recognition_opt_out IN (0, 1)),
                    updated_at TEXT NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS notification_preferences (
                    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    project_enabled INTEGER NOT NULL DEFAULT 1 CHECK (project_enabled IN (0, 1)),
                    team_enabled INTEGER NOT NULL DEFAULT 1 CHECK (team_enabled IN (0, 1)),
                    academic_enabled INTEGER NOT NULL DEFAULT 1 CHECK (academic_enabled IN (0, 1)),
                    opportunity_enabled INTEGER NOT NULL DEFAULT 1 CHECK (opportunity_enabled IN (0, 1)),
                    achievement_enabled INTEGER NOT NULL DEFAULT 1 CHECK (achievement_enabled IN (0, 1)),
                    email_enabled INTEGER NOT NULL DEFAULT 0 CHECK (email_enabled IN (0, 1)),
                    updated_at TEXT NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS notification_email_outbox (
                    id TEXT PRIMARY KEY,
                    notification_id TEXT NOT NULL UNIQUE REFERENCES notifications(id) ON DELETE CASCADE,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    recipient_email TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    body TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'Pending'
                        CHECK (status IN ('Pending', 'Sending', 'Sent')),
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    sent_at TEXT
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS notification_email_pending
                    ON notification_email_outbox(status, created_at)
                """,
                """
                CREATE TABLE IF NOT EXISTS achievement_catalog (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    description TEXT NOT NULL
                )
                """,
                """
                CREATE TABLE IF NOT EXISTS user_achievements (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    achievement_id TEXT NOT NULL REFERENCES achievement_catalog(id) ON DELETE RESTRICT,
                    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
                    evidence_type TEXT NOT NULL,
                    evidence_id TEXT NOT NULL,
                    evidence_summary TEXT NOT NULL,
                    earned_at TEXT NOT NULL,
                    UNIQUE(user_id, achievement_id)
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS user_achievements_recent
                    ON user_achievements(user_id, earned_at DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS student_contributions (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
                    contribution_type TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'Individual'
                        CHECK (scope IN ('Individual', 'Team')),
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    evidence_type TEXT NOT NULL,
                    evidence_id TEXT NOT NULL,
                    verification_status TEXT NOT NULL DEFAULT 'Pending'
                        CHECK (verification_status IN ('Pending', 'Verified', 'Declined')),
                    verified_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    verification_note TEXT NOT NULL DEFAULT '',
                    verified_at TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(user_id, contribution_type, evidence_type, evidence_id)
                )
                """,
                """
                CREATE INDEX IF NOT EXISTS student_contributions_review
                    ON student_contributions(project_id, verification_status, created_at DESC)
                """,
                """
                CREATE INDEX IF NOT EXISTS student_contributions_user
                    ON student_contributions(user_id, created_at DESC)
                """,
                """
                CREATE TABLE IF NOT EXISTS portfolio_selections (
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    entry_type TEXT NOT NULL
                        CHECK (entry_type IN ('project', 'achievement', 'deliverable')),
                    resource_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, entry_type, resource_id)
                )
                """,
            ):
                connection.execute(statement)

            for achievement_id, name, category, description in ACHIEVEMENT_SEEDS:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO achievement_catalog (id, name, category, description)
                    VALUES (?, ?, ?, ?)
                    """,
                    (achievement_id, name, category, description),
                )
            connection.execute(
                """
                INSERT OR IGNORE INTO student_profiles (user_id, updated_at)
                SELECT id, ? FROM users
                """,
                (utc_text(),),
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO notification_preferences (user_id, updated_at)
                SELECT id, ? FROM users
                """,
                (utc_text(),),
            )
            connection.execute(
                """
                INSERT INTO schema_migrations (version, name, applied_at)
                VALUES (6, 'student engagement and private portfolios', ?)
                """,
                (utc_text(),),
            )
        task_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(project_tasks)")
        }
        if "completed_by_user_id" not in task_columns:
            connection.execute(
                "ALTER TABLE project_tasks ADD COLUMN completed_by_user_id "
                "INTEGER REFERENCES users(id) ON DELETE SET NULL"
            )


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"], timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def purge_expired_accounts(connection):
    now = utc_text()
    expired = connection.execute(
        "SELECT id FROM users WHERE retention_review_at IS NOT NULL AND retention_review_at <= ?",
        (now,),
    ).fetchall()
    if not expired:
        return
    expired_ids = {row["id"] for row in expired}
    for row in connection.execute("SELECT id, members_json FROM projects").fetchall():
        members = [
            member
            for member in json.loads(row["members_json"])
            if member.get("userId") not in expired_ids
        ]
        if len(members) != len(json.loads(row["members_json"])):
            connection.execute(
                "UPDATE projects SET members_json = ? WHERE id = ?",
                (json.dumps(members), row["id"]),
            )
    connection.executemany("DELETE FROM users WHERE id = ?", [(user_id,) for user_id in expired_ids])
    connection.commit()


def update_user_retention(connection, user_id):
    active_project = connection.execute(
        """
        SELECT 1 FROM projects p
        WHERE p.completed_at IS NULL AND p.id IN (
            SELECT project_id FROM applications WHERE user_id = ?
            UNION
            SELECT project_id FROM solutions WHERE user_id = ?
        )
        LIMIT 1
        """,
        (user_id, user_id),
    ).fetchone()
    if active_project:
        connection.execute("UPDATE users SET retention_review_at = NULL WHERE id = ?", (user_id,))
        return
    last_cycle = connection.execute(
        """
        SELECT MAX(p.completed_at) AS latest_completion
        FROM projects p
        WHERE p.completed_at IS NOT NULL AND p.id IN (
            SELECT project_id FROM applications WHERE user_id = ?
            UNION
            SELECT project_id FROM solutions WHERE user_id = ?
        )
        """,
        (user_id, user_id),
    ).fetchone()["latest_completion"]
    review_at = None
    if last_cycle:
        review_at = utc_text(
            datetime.fromisoformat(last_cycle) + timedelta(days=RETENTION_REVIEW_DAYS)
        )
    connection.execute(
        "UPDATE users SET retention_review_at = ? WHERE id = ?",
        (review_at, user_id),
    )


def get_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = get_db().execute(
        "SELECT * FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if user is None:
        session.clear()
        return None
    if (
        (not user["email_verified"] and not allows_unverified_login())
        or session.get("session_version") != user["session_version"]
        or session.get("active_role") not in account_roles(user)
    ):
        session.clear()
        return None
    return user


def allows_unverified_login():
    return APP_ENV != "production" and app.config["ALLOW_UNVERIFIED_LOGIN"]


def account_roles(user):
    roles = {"student"}
    email = normalize_email(user["email"])
    for role in ("faculty", "partner", "coordinator"):
        if email in app.config.get(role.upper() + "_EMAILS", ()):
            roles.add(role)
    rows = get_db().execute(
        "SELECT role FROM user_roles WHERE user_id = ?",
        (user["id"],),
    ).fetchall()
    roles.update(row["role"] for row in rows)
    return roles


def public_user(user):
    return {
        "id": user["id"],
        "fullName": user["full_name"],
        "email": user["email"],
        "faculty": user["faculty"],
        "programme": user["programme"],
        "skills": json.loads(user["skills_json"]),
        "emailVerified": bool(user["email_verified"]),
        "role": session.get("active_role", "student"),
        "retentionReviewAt": user["retention_review_at"],
    }


def project_from_row(row):
    members = json.loads(row["members_json"])
    return {
        "id": row["id"],
        "shortName": row["short_name"] or row["title"],
        "universityId": row["university_id"],
        "submissionStatus": row["submission_status"],
        "submissionFeedback": row["submission_feedback"],
        "submissionReviewedAt": row["submission_reviewed_at"],
        "publishedAt": row["published_at"],
        "projectStatus": row["project_status"],
        "completionRequestedAt": row["completion_requested_at"],
        "completionNote": row["completion_note"],
        "facultyFeedback": row["faculty_feedback"],
        "terminatedAt": row["terminated_at"],
        "coordinatorUserId": row["coordinator_user_id"],
        "acceptsSolutions": row["owner_user_id"] is not None,
        "title": row["title"],
        "source": row["source"],
        "description": row["description"],
        "impact": row["impact"],
        "opportunityType": row["opportunity_type"],
        "discipline": row["discipline"],
        "problem": row["problem"],
        "objectives": row["objectives"],
        "expectedOutcomes": row["expected_outcomes"],
        "eligibility": row["eligibility"],
        "durationEstimate": row["duration_estimate"],
        "resourcesRequired": row["resources_required"],
        "applicationDeadline": row["application_deadline"],
        "rolesAvailable": json.loads(row["roles_available_json"]),
        "skillsRequired": json.loads(row["skills_required_json"]),
        "stage": row["stage"],
        "capacity": row["capacity"],
        "members": members,
        "completedAt": row["completed_at"],
    }


def submission_from_row(row, include_submitter=False, include_contact=False):
    submission = {
        "id": row["id"],
        "title": row["title"],
        "category": row["category"],
        "categoryDetail": row["category_detail"],
        "discipline": row["discipline"],
        "description": row["description"],
        "problem": row["problem"],
        "proposedApproach": row["proposed_approach"],
        "expectedOutcomes": row["expected_outcomes"],
        "beneficiaries": row["beneficiaries"],
        "skills": json.loads(row["skills_json"]),
        "preferredCollaborators": row["preferred_collaborators"],
        "durationEstimate": row["duration_estimate"],
        "resourcesRequired": row["resources_required"],
        "budgetEstimate": row["budget_estimate"],
        "visibility": row["visibility"],
        "status": row["status"],
        "reviewNote": row["review_note"],
        "convertedProjectId": row["converted_project_id"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }
    if include_submitter:
        submission.update(
            {
                "submitterName": row["submitter_name"],
                "submitterRole": row["submitter_role"],
            }
        )
    if include_contact:
        submission["submitterEmail"] = row["submitter_email"]
    return submission


def application_from_row(row, include_profile=False):
    result = {
        "id": row["id"],
        "projectId": row["project_id"],
        "projectTitle": row["project_title"],
        "skills": json.loads(row["skills_json"]),
        "motivation": row["motivation"],
        "status": row["status"],
        "createdAt": row["created_at"],
    }
    if include_profile:
        result.update(
            {
                "applicantName": row["full_name"],
                "email": row["email"],
                "admissionNumber": row["admission_number"],
                "faculty": row["faculty"],
                "programme": row["programme"],
                "profileSkills": json.loads(row["profile_skills_json"]),
                "retentionReviewAt": row["retention_review_at"],
            }
        )
    return result


class MailDeliveryError(Exception):
    pass


def send_verification_email(email, token):
    send_account_email(
        email,
        token,
        "verify",
        "Verify your Strathmore Solve account",
        "Verify your Strathmore Solve account",
    )


def send_password_reset_email(email, token):
    send_account_email(
        email,
        token,
        "reset",
        "Reset your Strathmore Solve password",
        "Reset your Strathmore Solve password",
    )


def is_console_email_mode():
    return (
        app.config["EMAIL_MODE"] == "console"
        and not app.config["SMTP_HOST"]
        and APP_ENV != "production"
    )


def account_email_notice(action):
    if is_console_email_mode():
        return (
            f"If an eligible account exists, its {action} link is printed in the server console. "
            "No email is sent in local mode."
        )
    return f"If an eligible account exists, we'll email a {action} link."


def send_account_email(email, token, action, subject, description):
    base_url = app.config["BASE_URL"].rstrip("/")
    action_url = f"{base_url}/#{action}={quote(token)}"
    smtp_host = app.config["SMTP_HOST"]
    if smtp_host:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = app.config["SMTP_FROM"]
        message["To"] = email
        message.set_content(
            f"{description} using this one-time link. It expires in 24 hours.\n\n{action_url}"
        )
        try:
            with smtplib.SMTP(smtp_host, app.config["SMTP_PORT"], timeout=15) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if app.config["SMTP_USER"]:
                    smtp.login(app.config["SMTP_USER"], app.config["SMTP_PASSWORD"])
                smtp.send_message(message)
            return
        except (OSError, smtplib.SMTPException) as error:
            raise MailDeliveryError("The verification email could not be sent.") from error

    if is_console_email_mode():
        print(f"LOCAL DEVELOPMENT {action.upper()} LINK for {email}: {action_url}", file=sys.stderr)
        return
    raise MailDeliveryError("Email verification is not configured.")


app = Flask(__name__, static_folder=str(ROOT / "assets"), static_url_path="/assets")
app.config.update(
    SECRET_KEY=os.environ.get("SOLVE_SECRET_KEY") or secrets.token_urlsafe(32),
    DATABASE=str(DATABASE),
    COORDINATOR_EMAILS={
        normalize_email(address)
        for address in os.environ.get("SOLVE_COORDINATOR_EMAILS", "").split(",")
        if normalize_email(address)
    },
    FACULTY_EMAILS={
        normalize_email(address)
        for address in os.environ.get("SOLVE_FACULTY_EMAILS", "").split(",")
        if normalize_email(address)
    },
    PARTNER_EMAILS={
        normalize_email(address)
        for address in os.environ.get("SOLVE_PARTNER_EMAILS", "").split(",")
        if normalize_email(address)
    },
    BASE_URL=os.environ.get("SOLVE_BASE_URL", "http://127.0.0.1:5000"),
    SMTP_HOST=os.environ.get("SOLVE_SMTP_HOST", ""),
    SMTP_PORT=int(os.environ.get("SOLVE_SMTP_PORT", "587")),
    SMTP_USER=os.environ.get("SOLVE_SMTP_USER", ""),
    SMTP_PASSWORD=os.environ.get("SOLVE_SMTP_PASSWORD", ""),
    SMTP_FROM=os.environ.get("SOLVE_SMTP_FROM", "Strathmore Solve <no-reply@strathmore.edu>"),
    EMAIL_MODE=os.environ.get("SOLVE_EMAIL_MODE", "console" if APP_ENV != "production" else "smtp"),
    ALLOW_UNVERIFIED_LOGIN=(
        APP_ENV != "production"
        and os.environ.get("SOLVE_ALLOW_UNVERIFIED_LOGIN", "true").strip().lower()
        not in {"0", "false", "no"}
    ),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=APP_ENV == "production",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    PROJECT_DOCUMENT_DIR=os.environ.get(
        "SOLVE_PROJECT_DOCUMENT_DIR", str(ROOT / "data" / "project-documents")
    ),
    MAX_CONTENT_LENGTH=MAX_PROJECT_DOCUMENT_SIZE + 1024 * 1024,
)
if APP_ENV == "production" and not os.environ.get("SOLVE_SECRET_KEY"):
    raise RuntimeError("SOLVE_SECRET_KEY must be configured outside local development.")
if APP_ENV == "production" and not app.config["SMTP_HOST"]:
    raise RuntimeError("A Strathmore-authorized SMTP relay must be configured before production use.")


@app.errorhandler(413)
def request_entity_too_large(_error):
    return jsonify(error="The upload exceeds the server's 10 MB per-file limit."), 413


init_database(app.config["DATABASE"])


@app.teardown_appcontext
def close_db(_error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


@app.before_request
def require_csrf_token():
    if request.path.startswith("/api/"):
        purge_expired_accounts(get_db())
    if request.path.startswith("/api/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        expected = session.get("csrf_token")
        supplied = request.headers.get("X-CSRF-Token", "")
        if not expected or not supplied or not hmac.compare_digest(expected, supplied):
            return jsonify(error="Session expired. Refresh and retry."), 403
    return None


@app.get("/")
def home():
    return send_from_directory(ROOT, "capstone-prototype.html")


@app.get("/portfolio/<token>")
def public_portfolio_page(token):
    profile = get_db().execute(
        """
        SELECT 1 FROM student_profiles
        WHERE public_token = ? AND portfolio_visibility = 'Public'
        """,
        (token,),
    ).fetchone()
    if profile is None:
        return jsonify(error="Portfolio unavailable."), 404
    return send_from_directory(ROOT, "capstone-prototype.html")


def solution_from_row(row, include_submitter=False):
    result = {
        "id": row["id"],
        "projectId": row["project_id"],
        "projectShortName": row["project_short_name"] or row["project_title"],
        "title": row["title"],
        "description": row["description"],
        "status": row["status"],
        "createdAt": row["created_at"],
    }
    if include_submitter:
        result["submitterName"] = (
            row["sample_submitter"] if row["user_id"] is None else "Student submission"
        )
        result["isSample"] = row["user_id"] is None
    return result


@app.get("/api/csrf")
def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify(token=session["csrf_token"])


@app.get("/api/me")
def me():
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    return jsonify(user=public_user(user))


@app.post("/api/auth/register")
def register():
    data = request.get_json(silent=True) or {}
    full_name = str(data.get("fullName", "")).strip()
    email = normalize_email(data.get("email"))
    admission_number = str(data.get("admissionNumber", "")).strip()
    faculty = str(data.get("faculty", "")).strip()
    programme = str(data.get("programme", "")).strip()
    password = str(data.get("password", ""))
    if not is_strathmore_email(email):
        return jsonify(error="Use a @strathmore.edu email."), 400
    if not full_name or len(full_name) > 100:
        return jsonify(error="Enter your full name."), 400
    if not admission_number or len(admission_number) > 40:
        return jsonify(error="Enter your admission number."), 400
    if not faculty or len(faculty) > 100 or not programme or len(programme) > 100:
        return jsonify(error="Enter your faculty and programme."), 400
    if len(password) < 12 or len(password) > 128:
        return jsonify(error="Password must be 12–128 characters."), 400
    if data.get("consent") is not True:
        return jsonify(error="Accept the data notice to continue."), 400
    try:
        skills = parse_skills(data.get("skills"))
        if not skills:
            return jsonify(error="Add a skill or interest."), 400
    except ValueError as error:
        return jsonify(error=str(error)), 400

    token = secrets.token_urlsafe(32)
    now = utc_now()
    try:
        connection = get_db()
        cursor = connection.execute(
            """
            INSERT INTO users
            (full_name, email, password_hash, admission_number, faculty, programme, skills_json,
             email_verified, verification_token_hash, verification_expires_at, consent_at,
             created_at, last_activity_at, retention_review_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)
            """,
            (
                full_name,
                email,
                generate_password_hash(password),
                admission_number,
                faculty,
                programme,
                json.dumps(skills),
                hash_token(token),
                utc_text(now + VERIFICATION_LIFETIME),
                utc_text(now),
                utc_text(now),
                utc_text(now),
                None,
            ),
        )
        user_id = cursor.lastrowid
        connection.execute(
            "INSERT INTO student_profiles (user_id, updated_at) VALUES (?, ?)",
            (user_id, utc_text()),
        )
        connection.execute(
            "INSERT INTO notification_preferences (user_id, updated_at) VALUES (?, ?)",
            (user_id, utc_text()),
        )
        create_notification(
            connection,
            user_id,
            None,
            "account_welcome",
            "account",
            str(user_id),
            "Welcome to Strathmore Solve. Complete your student profile to start building your portfolio.",
        )
        connection.commit()
    except sqlite3.IntegrityError:
        return jsonify(
            message=(
                account_email_notice("verification")
                + " Already registered? Sign in and request another link."
            )
        ), 202

    try:
        send_verification_email(email, token)
    except MailDeliveryError as error:
        app.logger.error("Verification email delivery failed for a pending account.")
        return jsonify(
            error=str(error),
            message="Account saved. Fix the email relay, then resend verification.",
        ), 503
    message = (
        "No email was sent in local mode. Open the verification link in the server console."
        if is_console_email_mode()
        else "Account created. Verify your email to sign in."
    )
    return jsonify(
        message=message
    ), 201


@app.post("/api/auth/resend-verification")
def resend_verification():
    data = request.get_json(silent=True) or {}
    email = normalize_email(data.get("email"))
    message = account_email_notice("verification")
    if not is_strathmore_email(email):
        return jsonify(message=message), 200
    connection = get_db()
    user = connection.execute(
        "SELECT id, email_verified FROM users WHERE email = ?",
        (email,),
    ).fetchone()
    if user is None or user["email_verified"]:
        return jsonify(message=message), 200

    token = secrets.token_urlsafe(32)
    connection.execute(
        "UPDATE users SET verification_token_hash = ?, verification_expires_at = ? WHERE id = ?",
        (hash_token(token), utc_text(utc_now() + VERIFICATION_LIFETIME), user["id"]),
    )
    connection.commit()
    try:
        send_verification_email(email, token)
    except MailDeliveryError:
        app.logger.error("Verification resend failed for a pending account.")
        return jsonify(error="Verification email unavailable. Try again later."), 503
    return jsonify(message=message), 200


@app.post("/api/auth/request-password-reset")
def request_password_reset():
    data = request.get_json(silent=True) or {}
    email = normalize_email(data.get("email"))
    generic_message = account_email_notice("password reset")
    if not is_strathmore_email(email):
        return jsonify(message=generic_message), 200
    connection = get_db()
    user = connection.execute(
        "SELECT id, email_verified FROM users WHERE email = ?",
        (email,),
    ).fetchone()
    if user is None or not user["email_verified"]:
        return jsonify(message=generic_message), 200
    token = secrets.token_urlsafe(32)
    connection.execute(
        "UPDATE users SET password_reset_token_hash = ?, password_reset_expires_at = ? WHERE id = ?",
        (hash_token(token), utc_text(utc_now() + VERIFICATION_LIFETIME), user["id"]),
    )
    connection.commit()
    try:
        send_password_reset_email(email, token)
    except MailDeliveryError:
        app.logger.error("Password-reset email delivery failed.")
        return jsonify(error="Email service unavailable. Try again later."), 503
    return jsonify(message=generic_message), 200


@app.post("/api/auth/reset-password")
def reset_password():
    data = request.get_json(silent=True) or {}
    token = str(data.get("token", ""))
    password = str(data.get("password", ""))
    if not token or len(token) > 200:
        return jsonify(error="Reset link invalid or expired."), 400
    if len(password) < 12 or len(password) > 128:
        return jsonify(error="Password must be 12–128 characters."), 400
    connection = get_db()
    user = connection.execute(
        """
        SELECT id, password_reset_expires_at FROM users
        WHERE password_reset_token_hash = ? AND email_verified = 1
        """,
        (hash_token(token),),
    ).fetchone()
    if user is None or datetime.fromisoformat(user["password_reset_expires_at"]) <= utc_now():
        return jsonify(error="Reset link invalid or expired."), 400
    connection.execute(
        """
        UPDATE users SET password_hash = ?, password_reset_token_hash = NULL,
        password_reset_expires_at = NULL, session_version = session_version + 1
        WHERE id = ?
        """,
        (generate_password_hash(password), user["id"]),
    )
    connection.commit()
    session.clear()
    return jsonify(message="Password updated. Sign in."), 200


@app.post("/api/auth/verify")
def verify_email():
    data = request.get_json(silent=True) or {}
    token = str(data.get("token", ""))
    if not token or len(token) > 200:
        return jsonify(error="Verification link invalid or expired."), 400
    connection = get_db()
    user = connection.execute(
        """
        SELECT id, verification_expires_at FROM users
        WHERE verification_token_hash = ? AND email_verified = 0
        """,
        (hash_token(token),),
    ).fetchone()
    if user is None or datetime.fromisoformat(user["verification_expires_at"]) <= utc_now():
        return jsonify(error="Verification link invalid or expired."), 400
    connection.execute(
        """
        UPDATE users SET email_verified = 1, verification_token_hash = NULL,
        verification_expires_at = NULL, last_activity_at = ? WHERE id = ?
        """,
        (utc_text(), user["id"]),
    )
    connection.commit()
    return jsonify(message="Email verified. Sign in."), 200


@app.post("/api/auth/login")
def login():
    def invalid_login_response(status_code):
        message = "Invalid email or password."
        if APP_ENV == "development":
            database_name = Path(app.config["DATABASE"]).name
            message += (
                " This local server uses "
                + database_name
                + "; local accounts are not shared across databases. Sign in at the same "
                "server you registered with, or use Reset password."
            )
        return jsonify(error=message), status_code

    data = request.get_json(silent=True) or {}
    email = normalize_email(data.get("email"))
    password = str(data.get("password", ""))
    requested_role = data.get("role")
    if requested_role is not None and (
        not isinstance(requested_role, str)
        or requested_role not in {"student", "faculty", "partner", "coordinator"}
    ):
        return jsonify(error="Choose a valid account type."), 400
    if not is_strathmore_email(email) or not password:
        return invalid_login_response(400)
    user = get_db().execute(
        "SELECT * FROM users WHERE email = ?",
        (email,),
    ).fetchone()
    if user is None or not check_password_hash(user["password_hash"], password):
        return invalid_login_response(401)
    if not user["email_verified"] and not allows_unverified_login():
        message = (
            "Open the verification link in server output."
            if is_console_email_mode()
            else "Verify your Strathmore email to sign in."
        )
        return jsonify(error=message), 403
    actual_roles = account_roles(user)
    requested_role = requested_role or "student"
    if requested_role not in actual_roles:
        session.pop("user_id", None)
        session.pop("session_version", None)
        session.pop("active_role", None)
        return jsonify(error="This account is not authorized for that role."), 403
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["session_version"] = user["session_version"]
    session["active_role"] = requested_role
    session["csrf_token"] = secrets.token_urlsafe(32)
    get_db().execute(
        "UPDATE users SET last_activity_at = ? WHERE id = ?",
        (utc_text(), user["id"]),
    )
    get_db().commit()
    return jsonify(user=public_user(user), csrfToken=session["csrf_token"]), 200


@app.post("/api/auth/logout")
def logout():
    session.clear()
    return jsonify(message="Signed out."), 200


def require_student():
    user = get_user()
    if user is None:
        return None, (jsonify(error="Sign in with a verified Strathmore account."), 401)
    if session.get("active_role") != "student":
        return None, (jsonify(error="Only student accounts can apply."), 403)
    return user, None


def require_coordinator():
    user = get_user()
    if user is None:
        return None, (jsonify(error="Sign in with a verified Strathmore account."), 401)
    if session.get("active_role") != "coordinator":
        return None, (jsonify(error="Coordinator access is not enabled for this account."), 403)
    return user, None


def require_faculty():
    user = get_user()
    if user is None:
        return None, (jsonify(error="Sign in with a verified Strathmore account."), 401)
    if session.get("active_role") != "faculty":
        return None, (jsonify(error="Faculty access is not enabled for this account."), 403)
    return user, None


def require_partner():
    user = get_user()
    if user is None:
        return None, (jsonify(error="Sign in with a verified Strathmore account."), 401)
    if session.get("active_role") != "partner":
        return None, (jsonify(error="Partner access is not enabled for this account."), 403)
    return user, None


def faculty_assigned_to_project(connection, project_id, faculty_user_id):
    return connection.execute(
        """
        SELECT 1 FROM project_supervisors
        WHERE project_id = ? AND faculty_user_id = ? AND removed_at IS NULL
        """,
        (project_id, faculty_user_id),
    ).fetchone() is not None


def require_assigned_faculty_project(project_id):
    faculty, error = require_faculty()
    if error:
        return None, None, error
    connection = get_db()
    project = connection.execute(
        "SELECT * FROM projects WHERE id = ?",
        (project_id,),
    ).fetchone()
    if project is None or not faculty_assigned_to_project(
        connection, project_id, faculty["id"]
    ):
        return None, None, (jsonify(error="Assigned project unavailable."), 404)
    return faculty, project, None


def claim_legacy_partner_projects(user, connection):
    partner_users = connection.execute(
        "SELECT user_id FROM user_roles WHERE role = 'partner'"
    ).fetchall()
    if len(partner_users) != 1 or partner_users[0]["user_id"] != user["id"]:
        return
    sample_project_ids = [project["id"] for project in DEFAULT_PROJECTS]
    placeholders = ", ".join("?" for _ in sample_project_ids)
    connection.execute(
        "UPDATE projects SET owner_user_id = ? "
        "WHERE id IN (" + placeholders + ") AND owner_user_id IS NULL",
        (user["id"], *sample_project_ids),
    )
    connection.commit()


@app.get("/api/projects")
def list_projects():
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    connection = get_db()
    partner = session.get("active_role") == "partner"
    if partner:
        claim_legacy_partner_projects(user, connection)
        rows = connection.execute(
            "SELECT * FROM projects WHERE owner_user_id = ? ORDER BY created_at, title",
            (user["id"],),
        ).fetchall()
    else:
        if session.get("active_role") == "coordinator":
            rows = connection.execute(
                "SELECT * FROM projects ORDER BY created_at, title"
            ).fetchall()
        elif session.get("active_role") == "faculty":
            rows = connection.execute(
                """
                SELECT p.* FROM projects p
                JOIN project_supervisors s ON s.project_id = p.id
                WHERE s.faculty_user_id = ? AND s.removed_at IS NULL
                    AND p.submission_status = 'Published'
                ORDER BY p.created_at, p.title
                """,
                (user["id"],),
            ).fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM projects WHERE submission_status = 'Published' ORDER BY created_at, title"
            ).fetchall()
    results = []
    coordinator = session.get("active_role") == "coordinator"
    for row in rows:
        project = project_from_row(row)
        if partner:
            results.append(
                {
                    "id": project["id"],
                    "shortName": project["shortName"],
                    "title": project["title"],
                    "source": project["source"],
                    "description": project["description"],
                    "impact": project["impact"],
                    "opportunityType": project["opportunityType"],
                    "submissionStatus": partner_submission_status(project["submissionStatus"]),
                    "projectStatus": project["projectStatus"],
                    "publishedAt": project["publishedAt"],
                    "expectedOutcomes": project["expectedOutcomes"],
                    "universityId": project["universityId"],
                    "members": [],
                    "capacity": project["capacity"],
                    "acceptsSolutions": project["acceptsSolutions"],
                    "discipline": project["discipline"],
                }
            )
            continue
        if not coordinator:
            accepted = connection.execute(
                "SELECT 1 FROM applications WHERE project_id = ? AND user_id = ? AND status = 'Approved'",
                (row["id"], user["id"]),
            ).fetchone()
            is_member = any(
                str(member.get("userId")) == str(user["id"])
                for member in project["members"]
            )
            project["viewerIsMember"] = bool(accepted or is_member)
            if not accepted and not is_member:
                project["members"] = [
                    member if not member.get("userId") else {"name": "Team member", "focus": "Joined"}
                    for member in project["members"]
                ]
        results.append(project)
    return jsonify(projects=results)


@app.post("/api/submissions")
def create_universal_submission():
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    data = request.get_json(silent=True) or {}
    try:
        fields = submission_payload(data)
    except ValueError as validation_error:
        return jsonify(error=str(validation_error)), 400

    submission_id = uuid.uuid4().hex
    now = utc_text()
    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO submissions (
                id, submitter_user_id, submitter_role, title, category, category_detail,
                discipline, description, problem, proposed_approach, expected_outcomes,
                beneficiaries, skills_json, preferred_collaborators, duration_estimate,
                resources_required, budget_estimate, visibility, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                submission_id,
                user["id"],
                session["active_role"],
                fields["title"],
                fields["category"],
                fields["category_detail"],
                fields["discipline"],
                fields["description"],
                fields["problem"],
                fields["proposed_approach"],
                fields["expected_outcomes"],
                fields["beneficiaries"],
                json.dumps(fields["skills"]),
                fields["preferred_collaborators"],
                fields["duration_estimate"],
                fields["resources_required"],
                fields["budget_estimate"],
                fields["visibility"],
                now,
                now,
            ),
        )
        if (
            session.get("active_role") == "student"
            and fields["category"] == "Ideas and concepts"
        ):
            record_student_contribution(
                connection, user["id"], None, "idea_submission",
                "Submitted an idea: " + fields["title"],
                fields["description"] or fields["problem"],
                "submission", submission_id,
                verification_status="Verified",
            )
            award_achievement(
                connection, user["id"], "idea_starter", "submission",
                submission_id, "Submitted " + fields["title"] + ".",
            )
        coordinators = connection.execute(
            "SELECT user_id FROM user_roles WHERE role = 'coordinator'"
        ).fetchall()
        for coordinator in coordinators:
            create_notification(
                connection, coordinator["user_id"], user,
                "submission_received", "submission", submission_id,
                "New submission received: " + fields["title"] + ".",
            )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Submission sent for coordinator review.", id=submission_id), 201


@app.get("/api/submissions/mine")
def list_my_submissions():
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    rows = get_db().execute(
        """
        SELECT * FROM submissions
        WHERE submitter_user_id = ?
        ORDER BY created_at DESC
        """,
        (user["id"],),
    ).fetchall()
    return jsonify(submissions=[submission_from_row(row) for row in rows])


@app.put("/api/submissions/<submission_id>")
def update_universal_submission(submission_id):
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    data = request.get_json(silent=True) or {}
    try:
        fields = submission_payload(data)
    except ValueError as validation_error:
        return jsonify(error=str(validation_error)), 400

    connection = get_db()
    submission = connection.execute(
        """
        SELECT status FROM submissions
        WHERE id = ? AND submitter_user_id = ?
        """,
        (submission_id, user["id"]),
    ).fetchone()
    if submission is None:
        return jsonify(error="Submission unavailable."), 404
    if submission["status"] != "Needs information":
        return jsonify(error="Only submissions returned for information can be edited."), 409
    connection.execute(
        """
        UPDATE submissions SET title = ?, category = ?, category_detail = ?, discipline = ?,
            description = ?, problem = ?, proposed_approach = ?, expected_outcomes = ?,
            beneficiaries = ?, skills_json = ?, preferred_collaborators = ?,
            duration_estimate = ?, resources_required = ?, budget_estimate = ?,
            visibility = ?, status = 'Submitted', review_note = NULL,
            reviewed_by_user_id = NULL, reviewed_at = NULL, updated_at = ?
        WHERE id = ? AND submitter_user_id = ?
        """,
        (
            fields["title"],
            fields["category"],
            fields["category_detail"],
            fields["discipline"],
            fields["description"],
            fields["problem"],
            fields["proposed_approach"],
            fields["expected_outcomes"],
            fields["beneficiaries"],
            json.dumps(fields["skills"]),
            fields["preferred_collaborators"],
            fields["duration_estimate"],
            fields["resources_required"],
            fields["budget_estimate"],
            fields["visibility"],
            utc_text(),
            submission_id,
            user["id"],
        ),
    )
    connection.commit()
    return jsonify(message="Updated submission sent back for review.")


@app.get("/api/coordinator/idea-submissions")
def list_coordinator_idea_submissions():
    _user, error = require_coordinator()
    if error:
        return error
    rows = get_db().execute(
        """
        SELECT s.*, u.full_name AS submitter_name, u.email AS submitter_email
        FROM submissions s
        JOIN users u ON u.id = s.submitter_user_id
        ORDER BY CASE s.status
            WHEN 'Submitted' THEN 0 WHEN 'Needs information' THEN 1 ELSE 2 END,
            s.created_at DESC
        """
    ).fetchall()
    return jsonify(
        submissions=[
            submission_from_row(row, include_submitter=True, include_contact=True)
            for row in rows
        ]
    )


@app.get("/api/ideas")
def list_ideas():
    user, error = require_idea_wall_user()
    if error:
        return error
    sort = request.args.get("sort", "recent")
    if sort not in {"recent", "popular", "discussed", "trending"}:
        return jsonify(error="Choose a valid Idea Wall sorting option."), 400
    try:
        page = int(request.args.get("page", "1"))
        per_page = int(request.args.get("perPage", "12"))
    except ValueError:
        return jsonify(error="Page and page size must be numbers."), 400
    if page < 1 or page > 10000 or per_page < 1 or per_page > 50:
        return jsonify(error="Choose a valid page and page size (1–50)."), 400
    filters = {
        "type": "idea",
        "q": request.args.get("q", "")[:120],
        "category": request.args.get("category", "")[:140],
        "discipline": request.args.get("discipline", "")[:120],
        "skill": request.args.get("skill", "")[:120],
        "collaboration": request.args.get("collaboration") == "1",
        "bookmarked": request.args.get("bookmarked") == "1",
    }
    rows, total = fetch_opportunity_rows(
        get_db(), user, filters, sort, per_page, (page - 1) * per_page
    )
    return jsonify(
        ideas=[opportunity_from_row(row, user) for row in rows],
        sort=sort,
        page=page,
        perPage=per_page,
        total=total,
        pages=(total + per_page - 1) // per_page,
    )


def visible_idea(connection, submission_id):
    return connection.execute(
        """
        SELECT id FROM submissions
        WHERE id = ? AND status = 'Approved' AND visibility = 'University'
        """,
        (submission_id,),
    ).fetchone()


def require_idea_wall_user():
    user = get_user()
    if user is None:
        return None, (jsonify(error="Sign in with a verified Strathmore account."), 401)
    if session.get("active_role") == "partner":
        return None, (jsonify(error="The Idea Wall is for the university community."), 403)
    return user, None


def fetch_opportunity_rows(connection, user, filters, sort, limit, offset, resource_id=None):
    idea_where = ["s.status = 'Approved'", "s.visibility = 'University'"]
    project_where = ["p.submission_status = 'Published'"]
    idea_params = []
    project_params = []
    query = filters.get("q", "").strip()
    if query:
        pattern = "%" + query + "%"
        idea_where.append(
            "(s.title LIKE ? OR s.category LIKE ? OR s.discipline LIKE ? "
            "OR s.description LIKE ? OR s.problem LIKE ? OR s.skills_json LIKE ? "
            "OR s.preferred_collaborators LIKE ?)"
        )
        project_where.append(
            "(p.title LIKE ? OR p.opportunity_type LIKE ? OR p.source LIKE ? "
            "OR p.description LIKE ? OR p.problem LIKE ? "
            "OR p.skills_required_json LIKE ? OR p.roles_available_json LIKE ?)"
        )
        idea_params.extend([pattern] * 7)
        project_params.extend([pattern] * 7)
    if filters.get("category"):
        idea_where.append("s.category = ?")
        project_where.append("p.opportunity_type = ?")
        idea_params.append(filters["category"])
        project_params.append(filters["category"])
    if filters.get("discipline"):
        idea_where.append("s.discipline = ?")
        project_where.append("1 = 0")
        idea_params.append(filters["discipline"])
    if filters.get("skill"):
        pattern = "%" + filters["skill"] + "%"
        idea_where.append("(s.skills_json LIKE ? OR s.preferred_collaborators LIKE ?)")
        project_where.append(
            "(p.skills_required_json LIKE ? OR p.roles_available_json LIKE ?)"
        )
        idea_params.extend([pattern, pattern])
        project_params.extend([pattern, pattern])
    if filters.get("collaboration"):
        idea_where.append("TRIM(s.preferred_collaborators) <> ''")
        project_where.append(
            "p.project_status = 'Active' AND p.completed_at IS NULL "
            "AND json_array_length(p.members_json) < p.capacity"
        )
    if filters.get("deadline") == "upcoming":
        idea_where.append("1 = 0")
        project_where.append(
            "p.application_deadline IS NOT NULL AND p.application_deadline >= ?"
        )
        project_params.append(date.today().isoformat())
    elif filters.get("deadline") == "expired":
        idea_where.append("1 = 0")
        project_where.append(
            "p.application_deadline IS NOT NULL AND p.application_deadline < ?"
        )
        project_params.append(date.today().isoformat())
    elif filters.get("deadline") == "none":
        project_where.append("(p.application_deadline IS NULL OR p.application_deadline = '')")
    if filters.get("bookmarked"):
        idea_where.append(
            "EXISTS (SELECT 1 FROM idea_bookmarks b "
            "WHERE b.submission_id = s.id AND b.user_id = ?)"
        )
        project_where.append(
            "EXISTS (SELECT 1 FROM project_bookmarks b "
            "WHERE b.project_id = p.id AND b.user_id = ?)"
        )
        idea_params.append(user["id"])
        project_params.append(user["id"])
    if resource_id:
        idea_where.append("s.id = ?")
        project_where.append("p.id = ?")
        idea_params.append(resource_id)
        project_params.append(resource_id)

    resource_type = filters.get("type", "")
    include_ideas = resource_type in {"", "idea"}
    include_projects = resource_type in {"", "project"}
    parts = []
    count_parts = []
    params = []
    count_params = []
    if include_ideas:
        parts.append(
            """
            SELECT 'idea' AS type, s.id, s.title, s.category, s.discipline,
                s.description, s.problem, s.proposed_approach AS objectives,
                s.expected_outcomes, s.skills_json, s.preferred_collaborators,
                s.duration_estimate, s.resources_required, NULL AS application_deadline,
                'Published' AS status, s.reviewed_at AS published_at, s.created_at,
                (SELECT COUNT(*) FROM idea_interests i WHERE i.submission_id = s.id) AS interest_count,
                (SELECT COUNT(*) FROM idea_comments c WHERE c.submission_id = s.id) AS comment_count,
                (SELECT COUNT(*) FROM idea_reactions r WHERE r.submission_id = s.id) AS support_count,
                (SELECT COUNT(*) FROM opportunity_shares sh
                    WHERE sh.target_type = 'idea' AND sh.target_id = s.id) AS share_count,
                u.full_name AS creator_name, s.submitter_role AS creator_role,
                s.submitter_user_id AS owner_user_id, NULL AS owner_name,
                NULL AS coordinator_user_id, NULL AS coordinator_name,
                s.category AS source, NULL AS project_status, 0 AS capacity,
                '[]' AS members_json, NULL AS eligibility, s.visibility,
                EXISTS(SELECT 1 FROM idea_interests i
                    WHERE i.submission_id = s.id AND i.user_id = ?) AS viewer_interested,
                EXISTS(SELECT 1 FROM idea_bookmarks b
                    WHERE b.submission_id = s.id AND b.user_id = ?) AS viewer_bookmarked,
                EXISTS(SELECT 1 FROM idea_reactions r
                    WHERE r.submission_id = s.id AND r.user_id = ?) AS viewer_supported,
                (SELECT status FROM idea_collaboration_requests r
                    WHERE r.submission_id = s.id AND r.requester_user_id = ?) AS viewer_collaboration_status,
                s.submitter_user_id AS owner_match
            FROM submissions s JOIN users u ON u.id = s.submitter_user_id
            WHERE """ + " AND ".join(idea_where)
        )
        count_parts.append(
            "SELECT s.id FROM submissions s WHERE " + " AND ".join(idea_where)
        )
        params.extend([user["id"]] * 4)
        params.extend(idea_params)
        count_params.extend(idea_params)
    if include_projects:
        parts.append(
            """
            SELECT 'project' AS type, p.id, p.title, p.opportunity_type AS category,
                '' AS discipline, p.description, p.problem, p.objectives,
                p.expected_outcomes, p.skills_required_json AS skills_json,
                p.roles_available_json AS preferred_collaborators, p.duration_estimate,
                p.resources_required, p.application_deadline, p.project_status AS status,
                p.published_at, p.created_at,
                (SELECT COUNT(*) FROM project_interests i WHERE i.project_id = p.id) AS interest_count,
                0 AS comment_count,
                (SELECT COUNT(*) FROM project_reactions r WHERE r.project_id = p.id) AS support_count,
                (SELECT COUNT(*) FROM opportunity_shares sh
                    WHERE sh.target_type = 'project' AND sh.target_id = p.id) AS share_count,
                p.source AS creator_name, 'organization' AS creator_role,
                p.owner_user_id, owner.full_name AS owner_name,
                p.coordinator_user_id, coordinator.full_name AS coordinator_name,
                p.source, p.project_status, p.capacity, p.members_json,
                p.eligibility, 'University' AS visibility,
                EXISTS(SELECT 1 FROM project_interests i
                    WHERE i.project_id = p.id AND i.user_id = ?) AS viewer_interested,
                EXISTS(SELECT 1 FROM project_bookmarks b
                    WHERE b.project_id = p.id AND b.user_id = ?) AS viewer_bookmarked,
                EXISTS(SELECT 1 FROM project_reactions r
                    WHERE r.project_id = p.id AND r.user_id = ?) AS viewer_supported,
                (SELECT status FROM project_collaboration_requests r
                    WHERE r.project_id = p.id AND r.requester_user_id = ?) AS viewer_collaboration_status,
                p.owner_user_id AS owner_match
            FROM projects p
            LEFT JOIN users owner ON owner.id = p.owner_user_id
            LEFT JOIN users coordinator ON coordinator.id = p.coordinator_user_id
            WHERE """ + " AND ".join(project_where)
        )
        count_parts.append("SELECT p.id FROM projects p WHERE " + " AND ".join(project_where))
        params.extend([user["id"]] * 4)
        params.extend(project_params)
        count_params.extend(project_params)

    ordering = {
        "recent": "published_at DESC, created_at DESC, id",
        "popular": "(interest_count + support_count) DESC, comment_count DESC, published_at DESC",
        "discussed": "comment_count DESC, published_at DESC, created_at DESC",
        "trending": "(interest_count * 2 + support_count + comment_count * 2 + share_count) DESC, published_at DESC",
        "deadline": "CASE WHEN application_deadline IS NULL THEN 1 ELSE 0 END, application_deadline, published_at DESC",
    }[sort]
    rows = connection.execute(
        "SELECT * FROM (" + " UNION ALL ".join(parts) + ") ORDER BY "
        + ordering + " LIMIT ? OFFSET ?",
        (*params, limit, offset),
    ).fetchall()
    total = connection.execute(
        "SELECT COUNT(*) FROM (" + " UNION ALL ".join(count_parts) + ")",
        count_params,
    ).fetchone()[0]
    return rows, total


def opportunity_from_row(row, user):
    is_idea = row["type"] == "idea"
    team_members = json.loads(row["members_json"])
    team_size = len(team_members) if not is_idea else None
    try:
        roles_available = json.loads(row["preferred_collaborators"])
        if not isinstance(roles_available, list):
            roles_available = []
    except (TypeError, json.JSONDecodeError):
        roles_available = [
            item.strip()
            for item in str(row["preferred_collaborators"] or "").split(",")
            if item.strip()
        ]
    project_accepting = (
        not is_idea
        and row["project_status"] == "Active"
        and team_size < row["capacity"]
        and (
            not row["application_deadline"]
            or row["application_deadline"] >= date.today().isoformat()
        )
    )
    collaboration_available = bool(roles_available) if is_idea else project_accepting
    staff_or_owner = (
        session.get("active_role") in {"coordinator", "faculty"}
        or row["owner_user_id"] == user["id"]
        or row["coordinator_user_id"] == user["id"]
    )
    return {
        "id": row["id"],
        "type": row["type"],
        "title": row["title"],
        "category": row["category"],
        "discipline": row["discipline"],
        "description": row["description"],
        "problem": row["problem"],
        "objectives": row["objectives"],
        "expectedOutcomes": row["expected_outcomes"],
        "skills": json.loads(row["skills_json"]),
        "eligibility": row["eligibility"] or ("University community" if is_idea else ""),
        "durationEstimate": row["duration_estimate"],
        "resourcesRequired": row["resources_required"],
        "applicationDeadline": row["application_deadline"],
        "status": row["status"],
        "publishedAt": row["published_at"],
        "createdAt": row["created_at"],
        "creatorName": row["creator_name"] or ("University community" if is_idea else "Challenge team"),
        "creatorLabel": (
            "Submitting organisation"
            if is_idea and row["creator_role"] == "partner"
            else "Creator" if is_idea else "Published by"
        ),
        "submitterName": row["creator_name"] if is_idea else None,
        "source": row["source"],
        "interestCount": row["interest_count"],
        "commentCount": row["comment_count"],
        "supportCount": row["support_count"],
        "shareCount": row["share_count"],
        "viewerInterested": bool(row["viewer_interested"]),
        "viewerBookmarked": bool(row["viewer_bookmarked"]),
        "viewerSupported": bool(row["viewer_supported"]),
        "viewerCollaborationStatus": row["viewer_collaboration_status"],
        "viewerOwnsIdea": bool(is_idea and row["owner_match"] == user["id"]),
        "teamSize": team_size,
        "teamCapacity": None if is_idea else row["capacity"],
        "rolesAvailable": roles_available,
        "collaborationAvailable": collaboration_available,
        "acceptingApplications": bool(project_accepting),
        "ownerName": row["owner_name"] if staff_or_owner else None,
        "coordinatorName": row["coordinator_name"] if staff_or_owner else None,
    }


@app.get("/api/opportunities")
def list_opportunities():
    user, error = require_idea_wall_user()
    if error:
        return error
    sort = request.args.get("sort", "recent")
    if sort not in {"recent", "popular", "discussed", "trending", "deadline"}:
        return jsonify(error="Choose a valid opportunity sorting option."), 400
    resource_type = request.args.get("type", "")
    if resource_type not in {"", "idea", "project"}:
        return jsonify(error="Choose an idea or project type."), 400
    deadline = request.args.get("deadline", "")
    if deadline not in {"", "upcoming", "expired", "none"}:
        return jsonify(error="Choose a valid deadline filter."), 400
    try:
        page = int(request.args.get("page", "1"))
        per_page = int(request.args.get("perPage", "12"))
    except ValueError:
        return jsonify(error="Page and page size must be numbers."), 400
    if page < 1 or page > 10000 or per_page < 1 or per_page > 50:
        return jsonify(error="Choose a valid page and page size (1–50)."), 400
    filters = {
        "type": resource_type,
        "q": request.args.get("q", "")[:120],
        "category": request.args.get("category", "")[:140],
        "discipline": request.args.get("discipline", "")[:120],
        "skill": request.args.get("skill", "")[:120],
        "deadline": deadline,
        "collaboration": request.args.get("collaboration") == "1",
        "bookmarked": request.args.get("bookmarked") == "1",
    }
    rows, total = fetch_opportunity_rows(
        get_db(), user, filters, sort, per_page, (page - 1) * per_page
    )
    return jsonify(
        opportunities=[opportunity_from_row(row, user) for row in rows],
        page=page,
        perPage=per_page,
        total=total,
        pages=(total + per_page - 1) // per_page,
        sort=sort,
    )


@app.get("/api/opportunities/<resource_type>/<resource_id>")
def get_opportunity_details(resource_type, resource_id):
    user, error = require_idea_wall_user()
    if error:
        return error
    if resource_type not in {"idea", "project"}:
        return jsonify(error="Opportunity type unavailable."), 404
    rows, _total = fetch_opportunity_rows(
        get_db(), user, {"type": resource_type}, "recent", 1, 0,
        resource_id=resource_id,
    )
    if not rows:
        return jsonify(error="Opportunity unavailable."), 404
    return jsonify(opportunity=opportunity_from_row(rows[0], user))


@app.get("/api/discovery/featured")
def featured_discoveries():
    user, error = require_idea_wall_user()
    if error:
        return error

    def section(filters, sort, limit=4):
        rows, _total = fetch_opportunity_rows(
            get_db(), user, filters, sort, limit, 0
        )
        return [opportunity_from_row(row, user) for row in rows]

    profile_skills = {
        skill.strip().casefold()
        for skill in json.loads(user["skills_json"])
        if skill.strip()
    }
    profile = (
        ensure_student_profile(get_db(), user["id"])
        if session.get("active_role") == "student"
        else None
    )
    if profile is not None:
        get_db().commit()
    interest_terms = set()
    preferred_categories = set()
    if profile is not None:
        for column in (
            "academic_interests_json", "areas_of_interest_json",
            "career_interests_json", "research_interests_json",
        ):
            interest_terms.update(
                item.casefold() for item in json.loads(profile[column])
            )
        preferred_categories = {
            item.casefold() for item in json.loads(profile["preferred_categories_json"])
        }
    categories = {
        row["category"]
        for row in get_db().execute(
            """
            SELECT DISTINCT s.category
            FROM idea_interests i JOIN submissions s ON s.id = i.submission_id
            WHERE i.user_id = ? AND s.status = 'Approved'
            """,
            (user["id"],),
        ).fetchall()
    }
    categories.update(
        row["category"]
        for row in get_db().execute(
            """
            SELECT DISTINCT p.opportunity_type AS category
            FROM project_interests i JOIN projects p ON p.id = i.project_id
            WHERE i.user_id = ? AND p.submission_status = 'Published'
            """,
            (user["id"],),
        ).fetchall()
    )
    candidates = section({}, "trending", 50)
    recommendations = []
    for opportunity in candidates:
        overlap = profile_skills.intersection(
            skill.casefold() for skill in opportunity["skills"]
        )
        category_match = opportunity["category"].casefold() in preferred_categories
        prior_interest_match = opportunity["category"] in categories
        text_match = {
            term for term in interest_terms
            if term and (
                term in opportunity["title"].casefold()
                or term in opportunity["summary"].casefold()
                or term in opportunity["discipline"].casefold()
            )
        }
        reasons = []
        if overlap:
            reasons.append("Matches your skills: " + ", ".join(sorted(overlap)))
        if category_match:
            reasons.append("Matches your preferred category: " + opportunity["category"])
        elif prior_interest_match:
            reasons.append("Similar to an opportunity you expressed interest in")
        if text_match:
            reasons.append("Related to your interests: " + ", ".join(sorted(text_match)))
        if reasons:
            opportunity["recommendationReason"] = ". ".join(reasons) + "."
            recommendations.append(opportunity)

    return jsonify(
        trending=candidates,
        recentlyPublished=section({}, "recent"),
        mostDiscussed=section({"type": "idea"}, "discussed"),
        seekingCollaborators=section(
            {"type": "project", "collaboration": True}, "recent"
        ),
        communityInitiatives=section(
            {"category": "Community initiatives"}, "recent"
        ),
        upcomingDeadlines=section({"deadline": "upcoming"}, "deadline"),
        recommended=recommendations[:4],
    )


@app.post("/api/opportunities/<resource_type>/<resource_id>/share")
def share_opportunity(resource_type, resource_id):
    user, error = require_idea_wall_user()
    if error:
        return error
    if resource_type not in {"idea", "project"}:
        return jsonify(error="Opportunity unavailable."), 404
    rows, _total = fetch_opportunity_rows(
        get_db(), user, {"type": resource_type}, "recent", 1, 0,
        resource_id=resource_id,
    )
    if not rows:
        return jsonify(error="Opportunity unavailable."), 404
    connection = get_db()
    connection.execute(
        """
        INSERT INTO opportunity_shares (id, user_id, target_type, target_id, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (uuid.uuid4().hex, user["id"], resource_type, resource_id, utc_text()),
    )
    connection.commit()
    share_url = (
        request.url_root.rstrip("/")
        + "/?opportunityType="
        + resource_type
        + "&opportunityId="
        + quote(resource_id)
    )
    return jsonify(message="Share link ready.", shareUrl=share_url)


@app.get("/api/ideas/collaboration-requests")
def list_idea_collaboration_requests():
    user, error = require_idea_wall_user()
    if error:
        return error
    rows = get_db().execute(
        """
        SELECT r.*, s.title AS idea_title, s.submitter_user_id,
            requester.full_name AS requester_name, owner.full_name AS owner_name
        FROM idea_collaboration_requests r
        JOIN submissions s ON s.id = r.submission_id
        JOIN users requester ON requester.id = r.requester_user_id
        JOIN users owner ON owner.id = s.submitter_user_id
        WHERE s.submitter_user_id = ? OR r.requester_user_id = ?
        ORDER BY r.created_at DESC, r.id
        """,
        (user["id"], user["id"]),
    ).fetchall()
    return jsonify(
        requests=[
            {
                "id": row["id"],
                "submissionId": row["submission_id"],
                "ideaTitle": row["idea_title"],
                "requesterName": row["requester_name"],
                "ownerName": row["owner_name"],
                "message": row["message"],
                "status": row["status"],
                "createdAt": row["created_at"],
                "canReview": row["submitter_user_id"] == user["id"],
            }
            for row in rows
        ]
    )


@app.get("/api/projects/collaboration-requests")
def list_project_collaboration_requests():
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    coordinator = session.get("active_role") == "coordinator"
    rows = get_db().execute(
        """
        SELECT r.*, p.title AS project_title, p.owner_user_id, p.coordinator_user_id,
            requester.full_name AS requester_name, requester.skills_json,
            owner.full_name AS owner_name
        FROM project_collaboration_requests r
        JOIN projects p ON p.id = r.project_id
        JOIN users requester ON requester.id = r.requester_user_id
        LEFT JOIN users owner ON owner.id = p.owner_user_id
        WHERE (? = 1 OR r.requester_user_id = ? OR p.owner_user_id = ?
            OR p.coordinator_user_id = ?)
        ORDER BY r.created_at DESC, r.id
        """,
        (int(coordinator), user["id"], user["id"], user["id"]),
    ).fetchall()
    return jsonify(
        requests=[
            {
                "id": row["id"],
                "projectId": row["project_id"],
                "projectTitle": row["project_title"],
                "requesterName": row["requester_name"],
                "skills": json.loads(row["skills_json"]),
                "ownerName": row["owner_name"],
                "message": row["message"],
                "status": row["status"],
                "createdAt": row["created_at"],
                "canReview": (
                    coordinator
                    or row["owner_user_id"] == user["id"]
                    or row["coordinator_user_id"] == user["id"]
                ),
            }
            for row in rows
        ]
    )


@app.post("/api/projects/<project_id>/collaboration-requests")
def create_project_collaboration_request(project_id):
    user, error = require_student()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    if not 5 <= len(message) <= 1000:
        return jsonify(error="Add a collaboration note between 5 and 1,000 characters."), 400
    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        project = connection.execute(
            """
            SELECT title, owner_user_id, coordinator_user_id, project_status,
                completed_at, capacity, members_json, submission_status,
                application_deadline
            FROM projects WHERE id = ?
            """,
            (project_id,),
        ).fetchone()
        if project is None or project["submission_status"] != "Published":
            connection.rollback()
            return jsonify(error="Project unavailable."), 404
        members = json.loads(project["members_json"])
        if project["project_status"] != "Active" or project["completed_at"] is not None:
            connection.rollback()
            return jsonify(error="This project is not recruiting."), 409
        if project["application_deadline"] and project["application_deadline"] < date.today().isoformat():
            connection.rollback()
            return jsonify(error="The application deadline has passed."), 409
        if len(members) >= project["capacity"]:
            connection.rollback()
            return jsonify(error="The project team is full."), 409
        if any(str(member.get("userId")) == str(user["id"]) for member in members):
            connection.rollback()
            return jsonify(error="You are already on this team."), 409
        existing_application = connection.execute(
            "SELECT 1 FROM applications WHERE project_id = ? AND user_id = ? "
            "AND status IN ('Pending', 'Approved')",
            (project_id, user["id"]),
        ).fetchone()
        if existing_application:
            connection.rollback()
            return jsonify(error="You already have an application for this project."), 409
        request_id = uuid.uuid4().hex
        now = utc_text()
        connection.execute(
            """
            INSERT INTO project_collaboration_requests (
                id, project_id, requester_user_id, message, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (request_id, project_id, user["id"], message, now, now),
        )
        recipient = project["owner_user_id"] or project["coordinator_user_id"]
        create_notification(
            connection,
            recipient,
            user,
            "project_collaboration_request",
            "project",
            project_id,
            user["full_name"] + " requested to join " + project["title"] + ".",
        )
        connection.commit()
    except sqlite3.IntegrityError:
        connection.rollback()
        return jsonify(error="You already requested to join this project."), 409
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Team request sent for approval.", id=request_id), 201


@app.post("/api/projects/collaboration-requests/<request_id>/decision")
def decide_project_collaboration_request(request_id):
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", "")).strip()
    if decision not in {"Accepted", "Declined"}:
        return jsonify(error="Choose Accept or Decline."), 400
    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        request_row = connection.execute(
            """
            SELECT r.*, p.title AS project_title, p.owner_user_id,
                p.coordinator_user_id, p.project_status, p.completed_at,
                p.capacity, p.members_json, requester.full_name, requester.skills_json
            FROM project_collaboration_requests r
            JOIN projects p ON p.id = r.project_id
            JOIN users requester ON requester.id = r.requester_user_id
            WHERE r.id = ?
            """,
            (request_id,),
        ).fetchone()
        if request_row is None:
            connection.rollback()
            return jsonify(error="Team request unavailable."), 404
        can_review = (
            session.get("active_role") == "coordinator"
            or request_row["owner_user_id"] == user["id"]
            or request_row["coordinator_user_id"] == user["id"]
        )
        if not can_review:
            connection.rollback()
            return jsonify(error="Only the project owner or coordinator can review this request."), 403
        if request_row["status"] != "Pending":
            connection.rollback()
            return jsonify(error="This team request has already been reviewed."), 409
        if decision == "Accepted":
            if (
                request_row["project_status"] != "Active"
                or request_row["completed_at"] is not None
            ):
                connection.rollback()
                return jsonify(error="This project is no longer recruiting."), 409
            members = json.loads(request_row["members_json"])
            if len(members) >= request_row["capacity"]:
                connection.rollback()
                return jsonify(error="The project team is full."), 409
            if any(
                str(member.get("userId")) == str(request_row["requester_user_id"])
                for member in members
            ):
                connection.rollback()
                return jsonify(error="The student is already on this team."), 409
            existing_student_ids = [
                member["userId"] for member in members if member.get("userId") is not None
            ]
            members.append(
                {
                    "name": request_row["full_name"],
                    "focus": ", ".join(json.loads(request_row["skills_json"])),
                    "userId": request_row["requester_user_id"],
                }
            )
            connection.execute(
                "UPDATE projects SET members_json = ? WHERE id = ?",
                (json.dumps(members), request_row["project_id"]),
            )
            connection.execute(
                "UPDATE users SET retention_review_at = NULL WHERE id = ?",
                (request_row["requester_user_id"],),
            )
            ensure_project_milestones(connection, request_row["project_id"])
            if not any(member.get("userId") is not None for member in members[:-1]):
                template_key = template_key_for_opportunity_type(
                    connection.execute(
                        "SELECT opportunity_type FROM projects WHERE id = ?",
                        (request_row["project_id"],),
                    ).fetchone()[0]
                )
                connection.execute(
                    "UPDATE projects SET template_key = ? WHERE id = ?",
                    (template_key, request_row["project_id"]),
                )
                apply_project_template_milestones(
                    connection,
                    request_row["project_id"],
                    template_key,
                )
            record_project_activity(
                connection,
                request_row["project_id"],
                user["id"],
                "team_member_accepted",
                request_row["full_name"] + " joined the project team.",
                "project",
                request_row["project_id"],
            )
            record_student_contribution(
                connection,
                request_row["requester_user_id"],
                request_row["project_id"],
                "team_participation",
                "Joined a project team",
                "Accepted project collaboration request.",
                "collaboration_request",
                request_id,
                scope="Team",
                verification_status="Verified",
                verified_by_user_id=user["id"],
            )
            award_achievement(
                connection, request_row["requester_user_id"], "team_player",
                "collaboration_request", request_id,
                "Accepted into " + request_row["project_title"] + ".",
                request_row["project_id"],
            )
            award_achievement(
                connection, request_row["requester_user_id"], "opportunity_explorer",
                "collaboration_request", request_id,
                "Joined " + request_row["project_title"] + " through a team request.",
                request_row["project_id"],
            )
            for existing_user_id in existing_student_ids:
                record_student_contribution(
                    connection, existing_user_id, request_row["project_id"],
                    "team_connection", "Welcomed a new teammate",
                    request_row["full_name"] + " joined the project team.",
                    "collaboration_request", request_id,
                    scope="Team", verification_status="Verified",
                    verified_by_user_id=user["id"],
                )
                award_achievement(
                    connection, existing_user_id, "connector",
                    "collaboration_request", request_id,
                    "Helped form the team for " + request_row["project_title"] + ".",
                    request_row["project_id"],
                )
        connection.execute(
            "UPDATE project_collaboration_requests SET status = ?, updated_at = ? WHERE id = ?",
            (decision, utc_text(), request_id),
        )
        create_notification(
            connection,
            request_row["requester_user_id"],
            user,
            "project_collaboration_decision",
            "project",
            request_row["project_id"],
            "Your request to join "
            + request_row["project_title"]
            + " was "
            + decision.lower()
            + ".",
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Team request " + decision.lower() + ".", status=decision)


@app.post("/api/ideas/<submission_id>/collaboration-requests")
def create_idea_collaboration_request(submission_id):
    user, error = require_idea_wall_user()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    if not 5 <= len(message) <= 1000:
        return jsonify(error="Add a collaboration note between 5 and 1,000 characters."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        idea = connection.execute(
            """
            SELECT submitter_user_id, title FROM submissions
            WHERE id = ? AND status = 'Approved' AND visibility = 'University'
            """,
            (submission_id,),
        ).fetchone()
        if idea is None:
            connection.rollback()
            return jsonify(error="Idea unavailable."), 404
        if idea["submitter_user_id"] == user["id"]:
            connection.rollback()
            return jsonify(error="You cannot request to collaborate on your own idea."), 409
        request_id = uuid.uuid4().hex
        now = utc_text()
        connection.execute(
            """
            INSERT INTO idea_collaboration_requests (
                id, submission_id, requester_user_id, message, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (request_id, submission_id, user["id"], message, now, now),
        )
        create_notification(
            connection,
            idea["submitter_user_id"],
            user,
            "collaboration_request",
            "idea",
            submission_id,
            user["full_name"] + " requested to collaborate on " + idea["title"] + ".",
        )
        connection.commit()
    except sqlite3.IntegrityError:
        connection.rollback()
        return jsonify(error="You already requested to collaborate on this idea."), 409
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Collaboration request sent.", id=request_id), 201


@app.post("/api/ideas/collaboration-requests/<request_id>/decision")
def decide_idea_collaboration_request(request_id):
    user, error = require_idea_wall_user()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", "")).strip()
    if decision not in {"Accepted", "Declined"}:
        return jsonify(error="Choose Accept or Decline."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        collaboration_request = connection.execute(
            """
            SELECT r.status, r.requester_user_id, r.submission_id,
                s.submitter_user_id, s.title
            FROM idea_collaboration_requests r
            JOIN submissions s ON s.id = r.submission_id
            WHERE r.id = ?
            """,
            (request_id,),
        ).fetchone()
        if collaboration_request is None:
            connection.rollback()
            return jsonify(error="Collaboration request unavailable."), 404
        if collaboration_request["submitter_user_id"] != user["id"]:
            connection.rollback()
            return jsonify(error="Only the idea owner can review this request."), 403
        if collaboration_request["status"] != "Pending":
            connection.rollback()
            return jsonify(error="This collaboration request has already been reviewed."), 409
        connection.execute(
            """
            UPDATE idea_collaboration_requests
            SET status = ?, updated_at = ?
            WHERE id = ?
            """,
            (decision, utc_text(), request_id),
        )
        create_notification(
            connection,
            collaboration_request["requester_user_id"],
            user,
            "collaboration_decision",
            "idea",
            collaboration_request["submission_id"],
            "Your collaboration request for "
            + collaboration_request["title"]
            + " was "
            + decision.lower()
            + ".",
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Collaboration decision saved.", status=decision)


def notification_preference_category(kind):
    if kind == "achievement_earned":
        return "achievement"
    if kind.startswith(("milestone_", "deliverable_", "final_evaluation_", "supervision_")):
        return "academic"
    if kind.startswith(("application_", "opportunity_", "partner_submission_", "submission_")):
        return "opportunity"
    if kind.startswith((
        "team_", "project_collaboration_", "task_", "discussion_", "contribution_",
    )):
        return "team"
    return "project"


def create_notification(connection, recipient_id, actor, kind, resource_type, resource_id, message):
    if not recipient_id or (actor is not None and recipient_id == actor["id"]):
        return
    category = notification_preference_category(kind)
    preferences = connection.execute(
        "SELECT * FROM notification_preferences WHERE user_id = ?",
        (recipient_id,),
    ).fetchone()
    if preferences is not None and not preferences[category + "_enabled"]:
        return
    notification_id = uuid.uuid4().hex
    connection.execute(
        """
        INSERT INTO notifications (
            id, user_id, actor_user_id, kind, resource_type, resource_id, message, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            notification_id,
            recipient_id,
            actor["id"] if actor is not None else None,
            kind,
            resource_type,
            resource_id,
            message,
            utc_text(),
        ),
    )
    if preferences is not None and preferences["email_enabled"] and app.config["SMTP_HOST"]:
        recipient = connection.execute(
            "SELECT email FROM users WHERE id = ?",
            (recipient_id,),
        ).fetchone()
        if recipient is not None:
            connection.execute(
                """
                INSERT INTO notification_email_outbox (
                    id, notification_id, user_id, recipient_email, subject, body, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uuid.uuid4().hex,
                    notification_id,
                    recipient_id,
                    recipient["email"],
                    "Strathmore Solve update",
                    message,
                    utc_text(),
                ),
            )


def notify_matching_students(connection, actor, project):
    project_skills = {
        skill.casefold() for skill in json.loads(project["skills_required_json"])
    }
    discipline = str(project["discipline"] or "").casefold()
    category = str(project["opportunity_type"] or "").casefold()
    recipients = connection.execute(
        """
        SELECT u.id, u.skills_json, sp.preferred_categories_json,
            sp.areas_of_interest_json, sp.research_interests_json,
            sp.career_interests_json
        FROM users u JOIN student_profiles sp ON sp.user_id = u.id
        """
    ).fetchall()
    for recipient in recipients:
        if recipient["id"] == actor["id"]:
            continue
        profile_skills = {
            skill.casefold() for skill in json.loads(recipient["skills_json"])
        }
        interests = set()
        preferred = {
            item.casefold() for item in json.loads(recipient["preferred_categories_json"])
        }
        for column in (
            "areas_of_interest_json", "research_interests_json", "career_interests_json",
        ):
            interests.update(
                item.casefold() for item in json.loads(recipient[column])
            )
        matching_skills = project_skills.intersection(profile_skills)
        matches_interest = any(
            interest and (interest in category or interest in discipline)
            for interest in interests
        )
        if matching_skills or category in preferred or matches_interest:
            reason = (
                " It matches your skills: " + ", ".join(sorted(matching_skills)) + "."
                if matching_skills
                else " It matches your saved opportunity interests."
            )
            create_notification(
                connection, recipient["id"], actor, "opportunity_published",
                "project", project["id"],
                "A new opportunity is available: " + project["title"] + "." + reason,
            )


def ensure_student_profile(connection, user_id):
    profile = connection.execute(
        """
        SELECT p.*, u.full_name, u.email, u.faculty, u.programme, u.skills_json
        FROM student_profiles p JOIN users u ON u.id = p.user_id
        WHERE p.user_id = ?
        """,
        (user_id,),
    ).fetchone()
    if profile is not None:
        return profile
    connection.execute(
        """
        INSERT OR IGNORE INTO student_profiles (user_id, updated_at)
        VALUES (?, ?)
        """,
        (user_id, utc_text()),
    )
    return connection.execute(
        """
        SELECT p.*, u.full_name, u.email, u.faculty, u.programme, u.skills_json
        FROM student_profiles p JOIN users u ON u.id = p.user_id
        WHERE p.user_id = ?
        """,
        (user_id,),
    ).fetchone()


def student_profile_completion(profile):
    if profile is None:
        return {"percent": 0, "complete": False}
    checks = [
        len(profile["bio"].strip()) >= 30,
        bool(json.loads(profile["skills_json"])),
        bool(json.loads(profile["academic_interests_json"])),
        bool(json.loads(profile["areas_of_interest_json"])),
        bool(json.loads(profile["languages_json"])),
        bool(json.loads(profile["career_interests_json"])),
        bool(json.loads(profile["research_interests_json"])),
        bool(json.loads(profile["skills_to_develop_json"])),
    ]
    percent = round(sum(checks) * 100 / len(checks))
    return {"percent": percent, "complete": percent == 100}


def record_student_contribution(
    connection,
    user_id,
    project_id,
    contribution_type,
    title,
    summary,
    evidence_type,
    evidence_id,
    scope="Individual",
    verification_status="Pending",
    verified_by_user_id=None,
):
    student = connection.execute(
        "SELECT id FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    if student is None:
        return None
    contribution_id = uuid.uuid4().hex
    now = utc_text()
    connection.execute(
        """
        INSERT OR IGNORE INTO student_contributions (
            id, user_id, project_id, contribution_type, scope, title, summary,
            evidence_type, evidence_id, verification_status, verified_by_user_id,
            verified_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            contribution_id, user_id, project_id, contribution_type, scope,
            title[:200], summary[:1000], evidence_type, str(evidence_id),
            verification_status, verified_by_user_id,
            now if verification_status == "Verified" else None, now,
        ),
    )
    row = connection.execute(
        """
        SELECT id FROM student_contributions
        WHERE user_id = ? AND contribution_type = ? AND evidence_type = ? AND evidence_id = ?
        """,
        (user_id, contribution_type, evidence_type, str(evidence_id)),
    ).fetchone()
    return row["id"] if row else None


def award_achievement(
    connection,
    user_id,
    achievement_id,
    evidence_type,
    evidence_id,
    evidence_summary,
    project_id=None,
):
    achievement = connection.execute(
        "SELECT name FROM achievement_catalog WHERE id = ?",
        (achievement_id,),
    ).fetchone()
    if achievement is None:
        raise ValueError("Unknown achievement.")
    cursor = connection.execute(
        """
        INSERT OR IGNORE INTO user_achievements (
            id, user_id, achievement_id, project_id, evidence_type,
            evidence_id, evidence_summary, earned_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            uuid.uuid4().hex, user_id, achievement_id, project_id,
            evidence_type, str(evidence_id), evidence_summary[:1000], utc_text(),
        ),
    )
    if cursor.rowcount:
        create_notification(
            connection,
            user_id,
            None,
            "achievement_earned",
            "achievement",
            achievement_id,
            "You earned the " + achievement["name"] + " achievement.",
        )
        return True
    return False


def award_for_verified_contribution(connection, contribution):
    awards = {
        "collaboration": "collaborator",
        "team_leadership": "team_leader",
        "mentorship": "mentor",
        "initiative_leadership": "initiative_leader",
        "community_impact": "community_contributor",
        "research_sharing": "knowledge_sharer",
    }
    achievement_id = awards.get(contribution["contribution_type"])
    if achievement_id:
        award_achievement(
            connection,
            contribution["user_id"],
            achievement_id,
            "contribution",
            contribution["id"],
            contribution["title"] + ": " + contribution["summary"],
            contribution["project_id"],
        )


def record_completed_team_outcome(connection, project, evidence_type, evidence_id, impact):
    community_project = "community" in str(project["opportunity_type"]).casefold()
    for member_id in project_member_ids(project):
        record_student_contribution(
            connection, int(member_id), project["id"], "project_outcome",
            "Completed project outcome",
            "Contributed to the completed outcome for " + project["title"] + ".",
            evidence_type, evidence_id, scope="Team",
            verification_status="Verified",
        )
        award_achievement(
            connection, int(member_id), "project_finisher",
            evidence_type, evidence_id,
            "Contributed to the academically approved outcome for " + project["title"] + ".",
            project["id"],
        )
        if impact:
            award_achievement(
                connection, int(member_id), "impact_maker",
                evidence_type, evidence_id,
                "The completed outcome for " + project["title"] + " was formally handed off.",
                project["id"],
            )
        if impact and community_project:
            record_student_contribution(
                connection, int(member_id), project["id"], "community_impact",
                "Contributed to a completed community project",
                "Contributed to the completed community outcome for " + project["title"] + ".",
                evidence_type, evidence_id, scope="Team",
                verification_status="Verified",
            )
            award_achievement(
                connection, int(member_id), "community_contributor",
                evidence_type, evidence_id,
                "Contributed to a completed community project: " + project["title"] + ".",
                project["id"],
            )


@app.after_request
def dispatch_notification_emails(response):
    if not app.config["SMTP_HOST"]:
        return response
    connection = get_db()
    for _ in range(5):
        connection.execute("BEGIN IMMEDIATE")
        queued = connection.execute(
            """
            SELECT * FROM notification_email_outbox
            WHERE status = 'Pending' ORDER BY created_at LIMIT 1
            """
        ).fetchone()
        if queued is None:
            connection.commit()
            break
        connection.execute(
            """
            UPDATE notification_email_outbox
            SET status = 'Sending', attempts = attempts + 1
            WHERE id = ? AND status = 'Pending'
            """,
            (queued["id"],),
        )
        connection.commit()
        message = EmailMessage()
        message["Subject"] = queued["subject"]
        message["From"] = app.config["SMTP_FROM"]
        message["To"] = queued["recipient_email"]
        message.set_content(
            queued["body"] + "\n\nOpen Strathmore Solve: " + app.config["BASE_URL"].rstrip("/")
        )
        try:
            with smtplib.SMTP(
                app.config["SMTP_HOST"], app.config["SMTP_PORT"], timeout=15
            ) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if app.config["SMTP_USER"]:
                    smtp.login(app.config["SMTP_USER"], app.config["SMTP_PASSWORD"])
                smtp.send_message(message)
        except (OSError, smtplib.SMTPException) as error:
            connection.execute(
                """
                UPDATE notification_email_outbox
                SET status = 'Pending', last_error = ?
                WHERE id = ?
                """,
                (str(error)[:500], queued["id"]),
            )
            connection.commit()
            app.logger.warning("Notification email delivery failed; queued for retry.")
            break
        connection.execute(
            """
            UPDATE notification_email_outbox
            SET status = 'Sent', sent_at = ?, last_error = ''
            WHERE id = ?
            """,
            (utc_text(), queued["id"]),
        )
        connection.commit()
    return response


@app.get("/api/notifications")
def list_notifications():
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    connection = get_db()
    try:
        page = max(1, int(request.args.get("page", "1")))
        per_page = min(100, max(1, int(request.args.get("perPage", "50"))))
    except ValueError:
        return jsonify(error="Page and page size must be integers."), 400
    total = connection.execute(
        "SELECT COUNT(*) FROM notifications WHERE user_id = ?",
        (user["id"],),
    ).fetchone()[0]
    rows = connection.execute(
        """
        SELECT id, kind, resource_type, resource_id, message, read_at, created_at
        FROM notifications WHERE user_id = ?
        ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?
        """,
        (user["id"], per_page, (page - 1) * per_page),
    ).fetchall()
    unread_count = connection.execute(
        "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND read_at IS NULL",
        (user["id"],),
    ).fetchone()[0]
    project_tables = {
        "handoff": ("project_handoffs", "id"),
        "evaluation": ("final_evaluations", "id"),
        "milestone_evidence": ("project_milestone_evidence", "id"),
        "deliverable": ("project_deliverables", "id"),
        "task": ("project_tasks", "id"),
        "discussion": ("project_discussion_posts", "id"),
        "research": ("project_research_entries", "id"),
        "contribution": ("student_contributions", "id"),
        "solution": ("solutions", "id"),
        "escalation": ("project_escalations", "id"),
        "supervision": ("supervision_logs", "id"),
    }

    def linked_project_id(row):
        if row["resource_type"] == "project":
            return row["resource_id"]
        if row["resource_type"] in {"submission", "idea"}:
            linked = connection.execute(
                "SELECT converted_project_id FROM submissions WHERE id = ?",
                (row["resource_id"],),
            ).fetchone()
            return linked["converted_project_id"] if linked else None
        if row["resource_type"] == "achievement":
            linked = connection.execute(
                """
                SELECT project_id FROM user_achievements
                WHERE user_id = ? AND achievement_id = ?
                """,
                (user["id"], row["resource_id"]),
            ).fetchone()
            return linked["project_id"] if linked else None
        table_info = project_tables.get(row["resource_type"])
        if table_info:
            table, key = table_info
            linked = connection.execute(
                "SELECT project_id FROM " + table + " WHERE " + key + " = ?",
                (row["resource_id"],),
            ).fetchone()
            return linked["project_id"] if linked else None
        return None

    return jsonify(
        notifications=[
            {
                "id": row["id"],
                "kind": row["kind"],
                "category": notification_preference_category(row["kind"]),
                "resourceType": row["resource_type"],
                "resourceId": row["resource_id"],
                "projectId": linked_project_id(row),
                "message": row["message"],
                "readAt": row["read_at"],
                "createdAt": row["created_at"],
            }
            for row in rows
        ],
        unreadCount=unread_count,
        page=page,
        perPage=per_page,
        total=total,
        pages=(total + per_page - 1) // per_page,
    )


@app.post("/api/notifications/read-all")
def mark_all_notifications_read():
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    connection = get_db()
    connection.execute(
        """
        UPDATE notifications SET read_at = ?
        WHERE user_id = ? AND read_at IS NULL
        """,
        (utc_text(), user["id"]),
    )
    connection.commit()
    return jsonify(message="All notifications marked as read.")


@app.get("/api/notifications/preferences")
def get_notification_preferences():
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    connection = get_db()
    connection.execute(
        """
        INSERT OR IGNORE INTO notification_preferences (user_id, updated_at)
        VALUES (?, ?)
        """,
        (user["id"], utc_text()),
    )
    connection.commit()
    preferences = connection.execute(
        "SELECT * FROM notification_preferences WHERE user_id = ?",
        (user["id"],),
    ).fetchone()
    return jsonify(preferences={
        "project": bool(preferences["project_enabled"]),
        "team": bool(preferences["team_enabled"]),
        "academic": bool(preferences["academic_enabled"]),
        "opportunity": bool(preferences["opportunity_enabled"]),
        "achievement": bool(preferences["achievement_enabled"]),
        "email": bool(preferences["email_enabled"]),
        "emailConfigured": bool(app.config["SMTP_HOST"]),
    })


@app.put("/api/notifications/preferences")
def update_notification_preferences():
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    data = request.get_json(silent=True) or {}
    keys = ("project", "team", "academic", "opportunity", "achievement", "email")
    if any(key not in data or not isinstance(data[key], bool) for key in keys):
        return jsonify(error="Choose true or false for every notification preference."), 400
    if data["email"] and not app.config["SMTP_HOST"]:
        return jsonify(error="Email notifications are unavailable because email is not configured."), 409
    connection = get_db()
    connection.execute(
        """
        INSERT INTO notification_preferences (
            user_id, project_enabled, team_enabled, academic_enabled,
            opportunity_enabled, achievement_enabled, email_enabled, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            project_enabled = excluded.project_enabled,
            team_enabled = excluded.team_enabled,
            academic_enabled = excluded.academic_enabled,
            opportunity_enabled = excluded.opportunity_enabled,
            achievement_enabled = excluded.achievement_enabled,
            email_enabled = excluded.email_enabled,
            updated_at = excluded.updated_at
        """,
        (
            user["id"], int(data["project"]), int(data["team"]), int(data["academic"]),
            int(data["opportunity"]), int(data["achievement"]), int(data["email"]), utc_text(),
        ),
    )
    if not data["email"]:
        connection.execute(
            """
            DELETE FROM notification_email_outbox
            WHERE user_id = ? AND status = 'Pending'
            """,
            (user["id"],),
        )
    connection.commit()
    return jsonify(message="Notification preferences saved.")


@app.post("/api/notifications/<notification_id>/read")
def mark_notification_read(notification_id):
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    connection = get_db()
    cursor = connection.execute(
        """
        UPDATE notifications SET read_at = ?
        WHERE id = ? AND user_id = ? AND read_at IS NULL
        """,
        (utc_text(), notification_id, user["id"]),
    )
    connection.commit()
    if cursor.rowcount == 0:
        exists = connection.execute(
            "SELECT 1 FROM notifications WHERE id = ? AND user_id = ?",
            (notification_id, user["id"]),
        ).fetchone()
        if not exists:
            return jsonify(error="Notification unavailable."), 404
    return jsonify(message="Notification marked as read.")


def require_student_profile_access():
    user = get_user()
    if user is None:
        return None, (jsonify(error="Sign in with a verified Strathmore account."), 401)
    if session.get("active_role") != "student":
        return None, (jsonify(error="Student profile access is available only in the student role."), 403)
    return user, None


def parse_profile_list(value, field_name):
    if not isinstance(value, list) or len(value) > 15:
        raise ValueError(field_name + " must be a list of up to 15 items.")
    result = []
    seen = set()
    for item in value:
        if not isinstance(item, str):
            raise ValueError(field_name + " entries must be text.")
        clean = item.strip()
        if not 1 <= len(clean) <= 80:
            raise ValueError(field_name + " entries must be 1–80 characters.")
        folded = clean.casefold()
        if folded not in seen:
            seen.add(folded)
            result.append(clean)
    return result


def student_portfolio_records(connection, user_id, public_view=False, visibility=None, public_token=None):
    profile = ensure_student_profile(connection, user_id)
    if profile is None:
        return None
    selected = {
        row["entry_type"]: set()
        for row in connection.execute(
            "SELECT DISTINCT entry_type FROM portfolio_selections WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    }
    for row in connection.execute(
        "SELECT entry_type, resource_id FROM portfolio_selections WHERE user_id = ?",
        (user_id,),
    ).fetchall():
        selected.setdefault(row["entry_type"], set()).add(row["resource_id"])

    all_projects = []
    project_rows = connection.execute(
        """
        SELECT * FROM projects WHERE submission_status = 'Published'
        ORDER BY COALESCE(completed_at, created_at) DESC
        """
    ).fetchall()
    for project in project_rows:
        if not project_user_is_member(connection, project, user_id):
            continue
        members = json.loads(project["members_json"])
        all_projects.append({
            "id": project["id"],
            "title": project["title"],
            "shortName": project["short_name"] or project["title"],
            "summary": project["description"],
            "impact": project["impact"],
            "discipline": project["discipline"],
            "opportunityType": project["opportunity_type"],
            "status": project["project_status"],
            "stage": project["stage"],
            "skills": json.loads(project["skills_required_json"]),
            "teamSize": sum(member.get("userId") is not None for member in members),
            "createdAt": project["created_at"],
            "completedAt": project["completed_at"],
        })

    earned_rows = connection.execute(
        """
        SELECT a.id, a.name, a.category, a.description, ua.project_id, ua.evidence_summary,
            ua.earned_at
        FROM user_achievements ua JOIN achievement_catalog a ON a.id = ua.achievement_id
        WHERE ua.user_id = ? ORDER BY ua.earned_at DESC, a.name
        """,
        (user_id,),
    ).fetchall()
    all_achievements = [
        {
            "id": row["id"], "name": row["name"], "category": row["category"],
            "description": row["description"], "projectId": row["project_id"],
            "evidence": row["evidence_summary"], "earnedAt": row["earned_at"],
        }
        for row in earned_rows
    ]

    all_deliverables = []
    deliverable_rows = connection.execute(
        """
        SELECT d.id, d.project_id, d.title, d.description, d.deliverable_type,
            d.submitted_at, p.title AS project_title, p.owner_user_id, p.members_json,
            p.project_status, d.portfolio_shareable
        FROM project_deliverables d JOIN projects p ON p.id = d.project_id
        WHERE d.status = 'Approved' AND d.is_final = 1 AND d.portfolio_shareable = 1
            AND p.project_status = 'Completed' AND p.submission_status = 'Published'
        ORDER BY d.submitted_at DESC
        """
    ).fetchall()
    for row in deliverable_rows:
        project = connection.execute(
            "SELECT * FROM projects WHERE id = ?",
            (row["project_id"],),
        ).fetchone()
        if project is None or not project_user_is_member(connection, project, user_id):
            continue
        if row["owner_user_id"] is not None and connection.execute(
            """
            SELECT 1 FROM project_handoffs
            WHERE project_id = ? AND status = 'Completed'
            LIMIT 1
            """,
            (row["project_id"],),
        ).fetchone() is None:
            continue
        all_deliverables.append({
            "id": row["id"], "projectId": row["project_id"],
            "projectTitle": row["project_title"], "title": row["title"],
            "description": row["description"], "type": row["deliverable_type"],
            "approved": True, "submittedAt": row["submitted_at"],
            "downloadUrl": "/api/student/portfolio/deliverables/" + row["id"],
        })

    if public_view:
        projects = [item for item in all_projects if item["id"] in selected.get("project", set())]
        achievements = [
            item for item in all_achievements if item["id"] in selected.get("achievement", set())
        ]
        deliverables = [
            item for item in all_deliverables
            if item["id"] in selected.get("deliverable", set())
        ]
        for item in deliverables:
            item["downloadUrl"] = (
                "/api/portfolios/public/" + public_token
                + "/deliverables/" + item["id"]
                if public_token else None
            )
        visible_project_ids = {item["id"] for item in projects}
        contribution_rows = connection.execute(
            """
            SELECT c.contribution_type, c.scope, c.title, c.summary, c.project_id, c.created_at,
                p.title AS project_title
            FROM student_contributions c LEFT JOIN projects p ON p.id = c.project_id
            WHERE c.user_id = ? AND c.verification_status = 'Verified'
            ORDER BY c.created_at DESC LIMIT 100
            """,
            (user_id,),
        ).fetchall()
        contributions = [
            {
                "type": row["contribution_type"], "scope": row["scope"],
                "title": row["title"], "summary": row["summary"],
                "projectTitle": row["project_title"], "createdAt": row["created_at"],
            }
            for row in contribution_rows
            if row["project_id"] in visible_project_ids
        ]
        timeline = [
            {
                "title": item["title"], "summary": item["summary"],
                "createdAt": item["createdAt"], "projectTitle": item["projectTitle"],
                "status": "Verified",
            }
            for item in contributions
        ]
        timeline.extend([
            {
                "title": "Achievement earned: " + item["name"],
                "summary": item["description"], "createdAt": item["earnedAt"],
                "projectTitle": None, "status": "Verified",
            }
            for item in achievements
        ])
    else:
        projects = all_projects
        achievements = all_achievements
        deliverables = all_deliverables
        contribution_rows = connection.execute(
            """
            SELECT c.*, p.title AS project_title
            FROM student_contributions c LEFT JOIN projects p ON p.id = c.project_id
            WHERE c.user_id = ? ORDER BY c.created_at DESC LIMIT 100
            """,
            (user_id,),
        ).fetchall()
        contributions = [
            {
                "id": row["id"], "type": row["contribution_type"], "scope": row["scope"],
                "title": row["title"], "summary": row["summary"],
                "verificationStatus": row["verification_status"],
                "verificationNote": row["verification_note"],
                "projectId": row["project_id"], "projectTitle": row["project_title"],
                "createdAt": row["created_at"],
            }
            for row in contribution_rows
        ]
        timeline = [
            {
                "title": contribution["title"],
                "summary": contribution["summary"],
                "createdAt": contribution["created_at"],
                "projectTitle": contribution["project_title"],
                "status": contribution["verification_status"],
            }
            for contribution in contribution_rows
        ]

    timeline.extend(
        {
            "title": achievement["name"],
            "summary": achievement["description"],
            "createdAt": achievement["earnedAt"],
            "projectTitle": None,
            "status": "Earned",
        }
        for achievement in achievements
    )
    available_achievements = [
        {
            "id": row["id"], "name": row["name"], "category": row["category"],
            "description": row["description"],
            "earned": row["id"] in {item["id"] for item in all_achievements},
        }
        for row in connection.execute(
            "SELECT id, name, category, description FROM achievement_catalog ORDER BY category, name"
        ).fetchall()
    ]
    public_profile = {
        "name": profile["full_name"],
        "faculty": profile["faculty"],
        "programme": profile["programme"],
        "bio": profile["bio"],
        "skills": json.loads(profile["skills_json"]),
        "academicInterests": json.loads(profile["academic_interests_json"]),
        "areasOfInterest": json.loads(profile["areas_of_interest_json"]),
        "languages": json.loads(profile["languages_json"]),
        "careerInterests": json.loads(profile["career_interests_json"]),
        "researchInterests": json.loads(profile["research_interests_json"]),
        "skillsToDevelop": json.loads(profile["skills_to_develop_json"]),
    }
    if profile["profile_image_key"]:
        public_profile["imageUrl"] = (
            "/api/portfolios/public/" + public_token + "/image"
            if public_view and public_token
            else "/api/student/profile/image"
        )
    completion = student_profile_completion(profile)
    timeline.sort(key=lambda item: item["createdAt"], reverse=True)
    return {
        "profile": public_profile,
        "profileCompletion": completion,
        "visibility": visibility or profile["portfolio_visibility"],
        "recognitionOptOut": bool(profile["recognition_opt_out"]),
        "publicUrl": (
            app.config["BASE_URL"].rstrip("/") + "/portfolio/" + profile["public_token"]
            if profile["public_token"] and profile["portfolio_visibility"] == "Public"
            else None
        ),
        "projects": projects,
        "achievements": achievements,
        "availableAchievements": available_achievements,
        "deliverables": deliverables,
        "availableProjects": all_projects,
        "availableDeliverables": all_deliverables,
        "contributions": contributions,
        "timeline": timeline,
        "statistics": {
            "projects": len(all_projects),
            "completedProjects": sum(item["status"] == "Completed" for item in all_projects),
            "verifiedContributions": connection.execute(
                """
                SELECT COUNT(*) FROM student_contributions
                WHERE user_id = ? AND verification_status = 'Verified'
                """,
                (user_id,),
            ).fetchone()[0],
            "achievements": len(all_achievements),
            "approvedDeliverables": len(all_deliverables),
        },
        "selected": {
            "projects": sorted(selected.get("project", set())),
            "achievements": sorted(selected.get("achievement", set())),
            "deliverables": sorted(selected.get("deliverable", set())),
        },
    }


def build_portfolio_pdf(portfolio):
    profile = portfolio["profile"]
    lines = [
        "Strathmore Solve - Student Portfolio",
        profile["name"],
        profile["faculty"] + " | " + profile["programme"],
        "",
        "Profile",
        profile["bio"] or "No biography added.",
        "Skills: " + (", ".join(profile["skills"]) or "Not specified"),
        "Interests: " + (", ".join(profile["areasOfInterest"]) or "Not specified"),
        "",
        "Project experience",
    ]
    for project in portfolio["projects"]:
        lines.extend([
            project["title"] + " - " + project["status"],
            project["summary"],
            "Impact: " + project["impact"],
            "Discipline: " + (project["discipline"] or "Not specified"),
            "",
        ])
    lines.append("Achievements")
    for achievement in portfolio["achievements"]:
        lines.append(
            achievement["name"] + " (" + achievement["category"] + ") - "
            + achievement["description"]
        )
    lines.extend(["", "Approved deliverables"])
    for deliverable in portfolio["deliverables"]:
        lines.append(
            deliverable["title"] + " - " + deliverable["type"]
            + " | " + deliverable["projectTitle"]
        )

    pages = []
    for line in lines:
        wrapped = textwrap.wrap(str(line), width=90) or [""]
        pages.extend(wrapped)
    page_chunks = [pages[index:index + 42] for index in range(0, max(len(pages), 1), 42)]
    font_id = 3 + 2 * len(page_chunks)
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: (
            "<< /Type /Pages /Kids ["
            + " ".join(
                str(3 + 2 * index) + " 0 R" for index in range(len(page_chunks))
            )
            + "] /Count " + str(len(page_chunks)) + " >>"
        ).encode("ascii"),
        font_id: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    for index, chunk in enumerate(page_chunks):
        page_id = 3 + 2 * index
        stream_id = page_id + 1
        commands = ["BT /F1 11 Tf 50 750 Td"]
        for line in chunk:
            safe_line = line.encode("cp1252", "replace").decode("cp1252")
            escaped = safe_line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            commands.append("(" + escaped + ") Tj 0 -16 Td")
        commands.append("ET")
        stream = "\n".join(commands).encode("cp1252")
        objects[page_id] = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            "/Resources << /Font << /F1 " + str(font_id) + " 0 R >> >> "
            "/Contents " + str(stream_id) + " 0 R >>"
        ).encode("ascii")
        objects[stream_id] = (
            b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
            + stream + b"\nendstream"
        )
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for object_id in range(1, font_id + 1):
        offsets.append(len(output))
        output.extend(
            str(object_id).encode("ascii") + b" 0 obj\n"
            + objects[object_id] + b"\nendobj\n"
        )
    xref_offset = len(output)
    output.extend(b"xref\n0 " + str(font_id + 1).encode("ascii") + b"\n")
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(("%010d 00000 n \n" % offset).encode("ascii"))
    output.extend(
        b"trailer\n<< /Size " + str(font_id + 1).encode("ascii")
        + b" /Root 1 0 R >>\nstartxref\n" + str(xref_offset).encode("ascii")
        + b"\n%%EOF\n"
    )
    return bytes(output)


@app.get("/api/student/profile")
def get_student_profile():
    user, error = require_student_profile_access()
    if error:
        return error
    connection = get_db()
    profile = ensure_student_profile(connection, user["id"])
    if profile is None:
        return jsonify(error="Student profile unavailable."), 404
    connection.commit()
    return jsonify(profile={
        "name": profile["full_name"], "email": profile["email"],
        "faculty": profile["faculty"], "programme": profile["programme"],
        "bio": profile["bio"], "skills": json.loads(profile["skills_json"]),
        "academicInterests": json.loads(profile["academic_interests_json"]),
        "areasOfInterest": json.loads(profile["areas_of_interest_json"]),
        "languages": json.loads(profile["languages_json"]),
        "careerInterests": json.loads(profile["career_interests_json"]),
        "preferredCategories": json.loads(profile["preferred_categories_json"]),
        "researchInterests": json.loads(profile["research_interests_json"]),
        "collaborationPreferences": json.loads(profile["collaboration_preferences_json"]),
        "skillsToDevelop": json.loads(profile["skills_to_develop_json"]),
        "profileImageUrl": "/api/student/profile/image" if profile["profile_image_key"] else None,
        "completion": student_profile_completion(profile),
    })


@app.put("/api/student/profile")
def update_student_profile():
    user, error = require_student_profile_access()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    connection = get_db()
    profile = ensure_student_profile(connection, user["id"])
    if profile is None:
        return jsonify(error="Student profile unavailable."), 404
    connection.commit()
    try:
        bio = str(data.get("bio", profile["bio"])).strip()
        if len(bio) > 1000:
            raise ValueError("Your profile biography must be 1,000 characters or fewer.")
        skills = parse_skills(data.get("skills", json.loads(profile["skills_json"])))
        field_names = {
            "academicInterests": "academic interests",
            "areasOfInterest": "areas of interest",
            "languages": "languages",
            "careerInterests": "career interests",
            "preferredCategories": "preferred opportunity categories",
            "researchInterests": "research interests",
            "collaborationPreferences": "collaboration preferences",
            "skillsToDevelop": "skills to develop",
        }
        profile_lists = {}
        for key, label in field_names.items():
            column = {
                "academicInterests": "academic_interests_json",
                "areasOfInterest": "areas_of_interest_json",
                "languages": "languages_json",
                "careerInterests": "career_interests_json",
                "preferredCategories": "preferred_categories_json",
                "researchInterests": "research_interests_json",
                "collaborationPreferences": "collaboration_preferences_json",
                "skillsToDevelop": "skills_to_develop_json",
            }[key]
            profile_lists[column] = parse_profile_list(
                data.get(key, json.loads(profile[column])),
                label,
            )
    except ValueError as validation_error:
        return jsonify(error=str(validation_error)), 400
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            UPDATE student_profiles SET bio = ?, academic_interests_json = ?,
                areas_of_interest_json = ?, languages_json = ?, career_interests_json = ?,
                preferred_categories_json = ?, research_interests_json = ?,
                collaboration_preferences_json = ?, skills_to_develop_json = ?, updated_at = ?
            WHERE user_id = ?
            """,
            (
                bio, json.dumps(profile_lists["academic_interests_json"]),
                json.dumps(profile_lists["areas_of_interest_json"]),
                json.dumps(profile_lists["languages_json"]),
                json.dumps(profile_lists["career_interests_json"]),
                json.dumps(profile_lists["preferred_categories_json"]),
                json.dumps(profile_lists["research_interests_json"]),
                json.dumps(profile_lists["collaboration_preferences_json"]),
                json.dumps(profile_lists["skills_to_develop_json"]),
                utc_text(), user["id"],
            ),
        )
        connection.execute(
            "UPDATE users SET skills_json = ? WHERE id = ?",
            (json.dumps(skills), user["id"]),
        )
        updated_profile = ensure_student_profile(connection, user["id"])
        completion = student_profile_completion(updated_profile)
        if completion["complete"]:
            award_achievement(
                connection, user["id"], "first_steps", "student_profile",
                str(user["id"]), "Completed all student profile sections.",
            )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Student profile saved.", completion=completion)


@app.post("/api/student/profile/image")
def upload_student_profile_image():
    user, error = require_student_profile_access()
    if error:
        return error
    uploaded = request.files.get("image")
    if uploaded is None or not uploaded.filename:
        return jsonify(error="Choose a profile image to upload."), 400
    original_name = secure_filename(uploaded.filename)
    suffix = Path(original_name).suffix.lower()
    allowed = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    if suffix not in allowed:
        return jsonify(error="Use a PNG, JPEG, or WebP profile image."), 400
    content = uploaded.stream.read(5 * 1024 * 1024 + 1)
    if not content or len(content) > 5 * 1024 * 1024:
        return jsonify(error="Profile images must be between 1 byte and 5 MB."), 400
    signatures = {
        ".png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": content.startswith(b"\xff\xd8\xff"),
        ".jpeg": content.startswith(b"\xff\xd8\xff"),
        ".webp": len(content) >= 12 and content.startswith(b"RIFF") and content[8:12] == b"WEBP",
    }
    if not signatures[suffix]:
        return jsonify(error="The file contents do not match the selected image type."), 400
    image_key = uuid.uuid4().hex + suffix
    image_directory = Path(app.config["PROJECT_DOCUMENT_DIR"]).resolve() / "profile-images"
    image_directory.mkdir(parents=True, exist_ok=True)
    image_path = image_directory / image_key
    image_path.write_bytes(content)
    connection = get_db()
    profile = ensure_student_profile(connection, user["id"])
    connection.commit()
    old_key = profile["profile_image_key"]
    try:
        connection.execute(
            """
            UPDATE student_profiles SET profile_image_key = ?, profile_image_name = ?,
                profile_image_type = ?, updated_at = ? WHERE user_id = ?
            """,
            (image_key, original_name[:200], allowed[suffix], utc_text(), user["id"]),
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        image_path.unlink(missing_ok=True)
        raise
    if old_key:
        (image_directory / old_key).unlink(missing_ok=True)
    return jsonify(message="Profile image saved.", imageUrl="/api/student/profile/image")


@app.get("/api/student/profile/image")
def get_student_profile_image():
    user, error = require_student_profile_access()
    if error:
        return error
    profile = ensure_student_profile(get_db(), user["id"])
    get_db().commit()
    if profile is None or not profile["profile_image_key"]:
        return jsonify(error="Profile image unavailable."), 404
    image_directory = Path(app.config["PROJECT_DOCUMENT_DIR"]).resolve() / "profile-images"
    return send_from_directory(
        image_directory, profile["profile_image_key"],
        mimetype=profile["profile_image_type"], conditional=True,
    )


@app.get("/api/student/portfolio")
def get_student_portfolio():
    user, error = require_student_profile_access()
    if error:
        return error
    connection = get_db()
    portfolio = student_portfolio_records(connection, user["id"])
    connection.commit()
    if portfolio is None:
        return jsonify(error="Student portfolio unavailable."), 404
    return jsonify(portfolio=portfolio)


@app.put("/api/student/portfolio/settings")
def update_student_portfolio_settings():
    user, error = require_student_profile_access()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    visibility = data.get("visibility")
    if visibility not in {"Private", "University", "Public"}:
        return jsonify(error="Choose Private, University, or Public visibility."), 400
    selection_keys = {
        "projects": "project",
        "achievements": "achievement",
        "deliverables": "deliverable",
    }
    selections = {}
    for key in selection_keys:
        value = data.get(key)
        if (
            not isinstance(value, list)
            or len(value) > 100
            or any(not isinstance(item, str) or not item or len(item) > 100 for item in value)
            or len(set(value)) != len(value)
        ):
            return jsonify(error="Portfolio selections must be unique lists of valid IDs."), 400
        selections[key] = value
    recognition_opt_out = data.get("recognitionOptOut", False)
    rotate_token = data.get("rotateToken", False)
    if not isinstance(recognition_opt_out, bool) or not isinstance(rotate_token, bool):
        return jsonify(error="Recognition and share-link options must be true or false."), 400

    connection = get_db()
    portfolio = student_portfolio_records(connection, user["id"])
    if portfolio is None:
        return jsonify(error="Student portfolio unavailable."), 404
    connection.commit()
    available = {
        "projects": {item["id"] for item in portfolio["availableProjects"]},
        "achievements": {
            row["id"] for row in connection.execute(
                "SELECT achievement_id AS id FROM user_achievements WHERE user_id = ?",
                (user["id"],),
            ).fetchall()
        },
        "deliverables": {item["id"] for item in portfolio["availableDeliverables"]},
    }
    if any(not set(selections[key]).issubset(available[key]) for key in selection_keys):
        return jsonify(error="One or more selected portfolio entries are unavailable or not approved for sharing."), 400
    token_row = connection.execute(
        "SELECT public_token FROM student_profiles WHERE user_id = ?",
        (user["id"],),
    ).fetchone()
    token = token_row["public_token"] if token_row else None
    if visibility == "Public" and (not token or rotate_token):
        token = secrets.token_urlsafe(32)
    if visibility != "Public":
        token = None
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            UPDATE student_profiles SET portfolio_visibility = ?, public_token = ?,
                recognition_opt_out = ?, updated_at = ? WHERE user_id = ?
            """,
            (visibility, token, int(recognition_opt_out), utc_text(), user["id"]),
        )
        connection.execute("DELETE FROM portfolio_selections WHERE user_id = ?", (user["id"],))
        for key, entry_type in selection_keys.items():
            connection.executemany(
                """
                INSERT INTO portfolio_selections (user_id, entry_type, resource_id, created_at)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (user["id"], entry_type, resource_id, utc_text())
                    for resource_id in selections[key]
                ],
            )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(
        message="Portfolio privacy and selections saved.",
        publicUrl=(
            app.config["BASE_URL"].rstrip("/") + "/portfolio/" + token
            if token else None
        ),
    )


def public_portfolio_response(user_id, visibility, token=None):
    portfolio = student_portfolio_records(
        get_db(), user_id, public_view=True, visibility=visibility, public_token=token
    )
    if portfolio is None:
        return None
    portfolio.pop("availableProjects", None)
    portfolio.pop("availableDeliverables", None)
    portfolio.pop("availableAchievements", None)
    portfolio.pop("selected", None)
    portfolio.pop("recognitionOptOut", None)
    portfolio.pop("publicUrl", None)
    portfolio.pop("profileCompletion", None)
    portfolio.pop("statistics", None)
    if visibility == "University" and portfolio["profile"].get("imageUrl"):
        portfolio["profile"]["imageUrl"] = (
            "/api/portfolios/university/" + str(user_id) + "/image"
        )
    if visibility == "University":
        for item in portfolio["deliverables"]:
            item["downloadUrl"] = (
                "/api/portfolios/university/" + str(user_id)
                + "/deliverables/" + item["id"]
            )
    return portfolio


@app.get("/api/portfolios/public/<token>")
def get_public_portfolio(token):
    if not 32 <= len(token) <= 128:
        return jsonify(error="Portfolio unavailable."), 404
    connection = get_db()
    profile = connection.execute(
        """
        SELECT user_id FROM student_profiles
        WHERE public_token = ? AND portfolio_visibility = 'Public'
        """,
        (token,),
    ).fetchone()
    if profile is None:
        return jsonify(error="Portfolio unavailable."), 404
    return jsonify(portfolio=public_portfolio_response(profile["user_id"], "Public", token))


@app.get("/api/portfolios/university/<int:user_id>")
def get_university_portfolio(user_id):
    viewer = get_user()
    if viewer is None:
        return jsonify(error="Sign in to view university portfolios."), 401
    if session.get("active_role") not in {"student", "faculty", "coordinator"}:
        return jsonify(error="Partner accounts cannot view student portfolios."), 403
    profile = get_db().execute(
        """
        SELECT portfolio_visibility FROM student_profiles
        WHERE user_id = ? AND portfolio_visibility IN ('University', 'Public')
        """,
        (user_id,),
    ).fetchone()
    if profile is None:
        return jsonify(error="Portfolio unavailable."), 404
    return jsonify(portfolio=public_portfolio_response(user_id, profile["portfolio_visibility"]))


@app.get("/api/portfolios/public/<token>/image")
def get_public_portfolio_image(token):
    profile = get_db().execute(
        """
        SELECT profile_image_key, profile_image_type FROM student_profiles
        WHERE public_token = ? AND portfolio_visibility = 'Public'
        """,
        (token,),
    ).fetchone()
    if profile is None or not profile["profile_image_key"]:
        return jsonify(error="Profile image unavailable."), 404
    image_directory = Path(app.config["PROJECT_DOCUMENT_DIR"]).resolve() / "profile-images"
    return send_from_directory(
        image_directory, profile["profile_image_key"],
        mimetype=profile["profile_image_type"], conditional=True,
    )


@app.get("/api/portfolios/public/<token>/deliverables/<deliverable_id>")
def download_public_portfolio_deliverable(token, deliverable_id):
    profile = get_db().execute(
        """
        SELECT user_id FROM student_profiles
        WHERE public_token = ? AND portfolio_visibility = 'Public'
        """,
        (token,),
    ).fetchone()
    if profile is None:
        return jsonify(error="Portfolio unavailable."), 404
    return download_authorized_portfolio_deliverable(
        profile["user_id"], deliverable_id
    )


@app.get("/api/portfolios/university/<int:user_id>/deliverables/<deliverable_id>")
def download_university_portfolio_deliverable(user_id, deliverable_id):
    viewer = get_user()
    if viewer is None:
        return jsonify(error="Sign in to view university portfolios."), 401
    if session.get("active_role") not in {"student", "faculty", "coordinator"}:
        return jsonify(error="Partner accounts cannot view student portfolios."), 403
    profile = get_db().execute(
        """
        SELECT portfolio_visibility FROM student_profiles
        WHERE user_id = ? AND portfolio_visibility IN ('University', 'Public')
        """,
        (user_id,),
    ).fetchone()
    if profile is None:
        return jsonify(error="Portfolio unavailable."), 404
    return download_authorized_portfolio_deliverable(user_id, deliverable_id)


def download_authorized_portfolio_deliverable(user_id, deliverable_id):
    connection = get_db()
    selected = connection.execute(
        """
        SELECT 1 FROM portfolio_selections
        WHERE user_id = ? AND entry_type = 'deliverable' AND resource_id = ?
        """,
        (user_id, deliverable_id),
    ).fetchone()
    deliverable = connection.execute(
        """
        SELECT d.document_id, d.id AS deliverable_id, p.*
        FROM project_deliverables d JOIN projects p ON p.id = d.project_id
        WHERE d.id = ? AND d.status = 'Approved' AND d.is_final = 1
            AND d.portfolio_shareable = 1 AND p.project_status = 'Completed'
            AND p.submission_status = 'Published'
        """,
        (deliverable_id,),
    ).fetchone()
    if selected is None or deliverable is None or not project_user_is_member(
        connection, deliverable, user_id
    ):
        return jsonify(error="This deliverable is not approved for this portfolio."), 404
    if deliverable["owner_user_id"] is not None and connection.execute(
        """
        SELECT 1 FROM project_handoffs
        WHERE project_id = ? AND status = 'Completed' LIMIT 1
        """,
        (deliverable["id"],),
    ).fetchone() is None:
        return jsonify(error="Partner-project deliverables are not public until handoff is completed."), 404
    document = connection.execute(
        "SELECT original_name, storage_key FROM project_documents WHERE id = ? AND project_id = ?",
        (deliverable["document_id"], deliverable["id"]),
    ).fetchone()
    if document is None:
        return jsonify(error="The approved deliverable has no downloadable file."), 404
    return send_from_directory(
        Path(app.config["PROJECT_DOCUMENT_DIR"]).resolve(),
        document["storage_key"], as_attachment=True, download_name=document["original_name"],
    )


@app.get("/api/portfolios/university/<int:user_id>/image")
def get_university_portfolio_image(user_id):
    viewer = get_user()
    if viewer is None:
        return jsonify(error="Sign in to view university portfolios."), 401
    if session.get("active_role") not in {"student", "faculty", "coordinator"}:
        return jsonify(error="Partner accounts cannot view student portfolios."), 403
    profile = get_db().execute(
        """
        SELECT profile_image_key, profile_image_type FROM student_profiles
        WHERE user_id = ? AND portfolio_visibility IN ('University', 'Public')
        """,
        (user_id,),
    ).fetchone()
    if profile is None or not profile["profile_image_key"]:
        return jsonify(error="Profile image unavailable."), 404
    image_directory = Path(app.config["PROJECT_DOCUMENT_DIR"]).resolve() / "profile-images"
    return send_from_directory(
        image_directory, profile["profile_image_key"],
        mimetype=profile["profile_image_type"], conditional=True,
    )


@app.get("/api/student/portfolio/deliverables/<deliverable_id>")
def download_portfolio_deliverable(deliverable_id):
    user, error = require_student_profile_access()
    if error:
        return error
    return download_authorized_portfolio_deliverable(user["id"], deliverable_id)


@app.get("/api/student/portfolio.pdf")
def download_student_portfolio_pdf():
    user, error = require_student_profile_access()
    if error:
        return error
    connection = get_db()
    portfolio = student_portfolio_records(connection, user["id"])
    connection.commit()
    if portfolio is None:
        return jsonify(error="Student portfolio unavailable."), 404
    return Response(
        build_portfolio_pdf(portfolio),
        mimetype="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="strathmore-solve-portfolio.pdf"'},
    )


@app.get("/api/portfolios/public/<token>.pdf")
def download_public_portfolio_pdf(token):
    if not 32 <= len(token) <= 128:
        return jsonify(error="Portfolio unavailable."), 404
    connection = get_db()
    profile = connection.execute(
        """
        SELECT user_id FROM student_profiles
        WHERE public_token = ? AND portfolio_visibility = 'Public'
        """,
        (token,),
    ).fetchone()
    if profile is None:
        return jsonify(error="Portfolio unavailable."), 404
    portfolio = public_portfolio_response(profile["user_id"], "Public", token)
    return Response(
        build_portfolio_pdf(portfolio),
        mimetype="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="student-portfolio.pdf"'},
    )


@app.get("/api/student/contributions")
def list_student_contributions():
    user, error = require_student_profile_access()
    if error:
        return error
    connection = get_db()
    rows = connection.execute(
        """
        SELECT c.*, p.title AS project_title
        FROM student_contributions c LEFT JOIN projects p ON p.id = c.project_id
        WHERE c.user_id = ? ORDER BY c.created_at DESC LIMIT 200
        """,
        (user["id"],),
    ).fetchall()
    return jsonify(contributions=[
        {
            "id": row["id"], "projectId": row["project_id"],
            "projectTitle": row["project_title"], "type": row["contribution_type"],
            "scope": row["scope"], "title": row["title"], "summary": row["summary"],
            "verificationStatus": row["verification_status"],
            "verificationNote": row["verification_note"],
            "createdAt": row["created_at"], "verifiedAt": row["verified_at"],
        }
        for row in rows
    ])


@app.get("/api/faculty/projects/<project_id>/contributions")
def list_faculty_project_contributions(project_id):
    _faculty, _project, error = require_assigned_faculty_project(project_id)
    if error:
        return error
    rows = get_db().execute(
        """
        SELECT c.*, u.full_name AS student_name
        FROM student_contributions c JOIN users u ON u.id = c.user_id
        WHERE c.project_id = ? ORDER BY
            CASE c.verification_status WHEN 'Pending' THEN 0 ELSE 1 END,
            c.created_at DESC LIMIT 200
        """,
        (project_id,),
    ).fetchall()
    return jsonify(contributions=[
        {
            "id": row["id"], "studentId": row["user_id"],
            "studentName": row["student_name"], "type": row["contribution_type"],
            "scope": row["scope"], "title": row["title"], "summary": row["summary"],
            "verificationStatus": row["verification_status"],
            "verificationNote": row["verification_note"],
            "createdAt": row["created_at"], "verifiedAt": row["verified_at"],
        }
        for row in rows
    ])


@app.post("/api/faculty/projects/<project_id>/contributions")
def create_faculty_endorsed_contribution(project_id):
    faculty, project, error = require_assigned_faculty_project(project_id)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    contribution_type = str(data.get("type", "")).strip()
    title = str(data.get("title", "")).strip()
    summary = str(data.get("summary", "")).strip()
    try:
        student_id = int(data.get("studentId"))
    except (TypeError, ValueError):
        return jsonify(error="Choose a valid student team member."), 400
    allowed_types = {
        "collaboration", "team_leadership", "mentorship",
        "initiative_leadership", "community_impact", "research_sharing",
    }
    if contribution_type not in allowed_types:
        return jsonify(error="Choose an authorised contribution category."), 400
    if not 3 <= len(title) <= 160 or not 20 <= len(summary) <= 1000:
        return jsonify(error="Add a title (3–160 characters) and evidence summary (20–1,000 characters)."), 400
    connection = get_db()
    if not project_user_is_member(connection, project, student_id):
        return jsonify(error="Only a current or accepted student project member can be recognised."), 403
    contribution_id = uuid.uuid4().hex
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO student_contributions (
                id, user_id, project_id, contribution_type, scope, title, summary,
                evidence_type, evidence_id, verification_status, verified_by_user_id,
                verification_note, verified_at, created_at
            ) VALUES (?, ?, ?, ?, 'Individual', ?, ?, 'faculty_endorsement', ?,
                'Verified', ?, ?, ?, ?)
            """,
            (
                contribution_id, student_id, project_id, contribution_type,
                title, summary, contribution_id, faculty["id"], summary,
                utc_text(), utc_text(),
            ),
        )
        contribution = connection.execute(
            "SELECT * FROM student_contributions WHERE id = ?",
            (contribution_id,),
        ).fetchone()
        award_for_verified_contribution(connection, contribution)
        create_notification(
            connection, student_id, faculty, "contribution_verified",
            "project", project_id,
            "Your supervisor verified a contribution: " + title + ".",
        )
        record_project_activity(
            connection, project_id, faculty["id"], "contribution_endorsed",
            "Faculty verified a student contribution.", "contribution", contribution_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Contribution endorsed and recorded.", id=contribution_id), 201


@app.post("/api/faculty/projects/<project_id>/contributions/<contribution_id>/decision")
def decide_student_contribution(project_id, contribution_id):
    faculty, _project, error = require_assigned_faculty_project(project_id)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", "")).strip()
    note = str(data.get("note", "")).strip()
    if decision not in {"Verified", "Declined"}:
        return jsonify(error="Choose Verified or Declined."), 400
    if decision == "Declined" and not 5 <= len(note) <= 1000:
        return jsonify(error="Explain why this contribution was not verified (5–1,000 characters)."), 400
    if decision == "Verified" and len(note) > 1000:
        return jsonify(error="Verification notes must be 1,000 characters or fewer."), 400
    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        contribution = connection.execute(
            """
            SELECT * FROM student_contributions
            WHERE id = ? AND project_id = ? AND verification_status = 'Pending'
            """,
            (contribution_id, project_id),
        ).fetchone()
        if contribution is None:
            connection.rollback()
            return jsonify(error="Pending contribution unavailable."), 404
        now = utc_text()
        connection.execute(
            """
            UPDATE student_contributions SET verification_status = ?,
                verified_by_user_id = ?, verification_note = ?, verified_at = ?
            WHERE id = ? AND verification_status = 'Pending'
            """,
            (decision, faculty["id"], note, now, contribution_id),
        )
        if decision == "Verified":
            contribution = connection.execute(
                "SELECT * FROM student_contributions WHERE id = ?",
                (contribution_id,),
            ).fetchone()
            award_for_verified_contribution(connection, contribution)
        create_notification(
            connection,
            contribution["user_id"],
            faculty,
            "contribution_verified" if decision == "Verified" else "contribution_declined",
            "project",
            project_id,
            "Your supervisor " + decision.lower() + " your contribution: "
            + contribution["title"] + ((". " + note) if note else ""),
        )
        record_project_activity(
            connection, project_id, faculty["id"], "contribution_" + decision.lower(),
            "Faculty " + decision.lower() + " a student contribution.",
            "contribution", contribution_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Contribution review saved.", status=decision)


@app.get("/api/recognition")
def public_recognition():
    connection = get_db()
    opted_in = """
        EXISTS (
            SELECT 1 FROM student_profiles sp
            WHERE sp.user_id = CAST(json_extract(member.value, '$.userId') AS INTEGER)
                AND sp.portfolio_visibility = 'Public' AND sp.recognition_opt_out = 0
                AND EXISTS (
                    SELECT 1 FROM portfolio_selections ps
                    WHERE ps.user_id = sp.user_id AND ps.entry_type = 'project'
                        AND ps.resource_id = p.id
                )
        )
    """
    teams = []
    for project in connection.execute(
        """
        SELECT p.id, p.title, p.discipline, p.opportunity_type, p.members_json,
            p.completed_at
        FROM projects p
        WHERE p.project_status = 'Completed' AND p.submission_status = 'Published'
        ORDER BY p.completed_at DESC LIMIT 100
        """
    ).fetchall():
        members = [
            member for member in json.loads(project["members_json"])
            if member.get("userId") is not None
        ]
        if not members:
            continue
        member_ids = [member["userId"] for member in members]
        opted_in_rows = connection.execute(
            """
            SELECT sp.user_id, u.full_name
            FROM student_profiles sp JOIN users u ON u.id = sp.user_id
            WHERE sp.user_id IN ({}) AND sp.portfolio_visibility = 'Public'
                AND sp.recognition_opt_out = 0
                AND EXISTS (
                    SELECT 1 FROM portfolio_selections ps
                    WHERE ps.user_id = sp.user_id AND ps.entry_type = 'project'
                        AND ps.resource_id = ?
                )
            """.format(",".join("?" for _ in member_ids)),
            tuple(member_ids) + (project["id"],),
        ).fetchall()
        if len(opted_in_rows) == len(set(member_ids)):
            teams.append({
                "id": project["id"], "title": project["title"],
                "discipline": project["discipline"],
                "type": project["opportunity_type"],
                "members": [row["full_name"] for row in opted_in_rows],
                "completedAt": project["completed_at"],
            })
    month_ago = utc_text(utc_now() - timedelta(days=30))
    monthly = connection.execute(
        """
        SELECT u.full_name, a.name AS achievement, ua.earned_at, p.title AS project_title
        FROM user_achievements ua
        JOIN users u ON u.id = ua.user_id
        JOIN achievement_catalog a ON a.id = ua.achievement_id
        JOIN student_profiles sp ON sp.user_id = ua.user_id
        LEFT JOIN projects p ON p.id = ua.project_id
        JOIN portfolio_selections ps ON ps.user_id = ua.user_id
            AND ps.entry_type = 'achievement' AND ps.resource_id = ua.achievement_id
        WHERE ua.earned_at >= ? AND sp.portfolio_visibility = 'Public'
            AND sp.recognition_opt_out = 0
        ORDER BY ua.earned_at DESC LIMIT 50
        """,
        (month_ago,),
    ).fetchall()
    research = connection.execute(
        """
        SELECT u.full_name, c.title, c.summary, p.title AS project_title, c.created_at
        FROM student_contributions c
        JOIN users u ON u.id = c.user_id
        JOIN projects p ON p.id = c.project_id
        JOIN student_profiles sp ON sp.user_id = c.user_id
        JOIN portfolio_selections ps ON ps.user_id = c.user_id
            AND ps.entry_type = 'project' AND ps.resource_id = c.project_id
        WHERE c.verification_status = 'Verified'
            AND c.contribution_type IN ('research_activity', 'research_sharing')
            AND sp.portfolio_visibility = 'Public' AND sp.recognition_opt_out = 0
        ORDER BY c.created_at DESC LIMIT 50
        """
    ).fetchall()
    community_projects = [
        item for item in teams
        if "community" in str(item["type"]).casefold()
    ]
    return jsonify(
        teamHighlights=teams[:12],
        communityImpact=community_projects[:12],
        researchContributions=[
            {
                "student": row["full_name"], "title": row["title"],
                "summary": row["summary"], "project": row["project_title"],
                "createdAt": row["created_at"],
            }
            for row in research
        ],
        monthlyAchievements=[
            {
                "student": row["full_name"], "achievement": row["achievement"],
                "project": row["project_title"], "earnedAt": row["earned_at"],
            }
            for row in monthly
        ],
        ranking=False,
    )


@app.post("/api/opportunities/<resource_type>/<resource_id>/<action>")
def toggle_opportunity_interaction(resource_type, resource_id, action):
    user, error = require_idea_wall_user()
    if error:
        return error
    if resource_type not in {"idea", "project"} or action not in {
        "interest", "bookmark", "support"
    }:
        return jsonify(error="Choose a valid opportunity action."), 404

    tables = {
        ("idea", "interest"): ("idea_interests", "submission_id"),
        ("idea", "bookmark"): ("idea_bookmarks", "submission_id"),
        ("idea", "support"): ("idea_reactions", "submission_id"),
        ("project", "interest"): ("project_interests", "project_id"),
        ("project", "bookmark"): ("project_bookmarks", "project_id"),
        ("project", "support"): ("project_reactions", "project_id"),
    }
    table, foreign_key = tables[(resource_type, action)]
    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        if resource_type == "idea":
            target = connection.execute(
                """
                SELECT s.title, s.submitter_user_id AS owner_id
                FROM submissions s
                WHERE s.id = ? AND s.status = 'Approved' AND s.visibility = 'University'
                """,
                (resource_id,),
            ).fetchone()
        else:
            target = connection.execute(
                """
                SELECT p.title, COALESCE(p.owner_user_id, p.coordinator_user_id) AS owner_id,
                    p.project_status, p.application_deadline
                FROM projects p WHERE p.id = ? AND p.submission_status = 'Published'
                """,
                (resource_id,),
            ).fetchone()
        if target is None:
            connection.rollback()
            return jsonify(error="Opportunity unavailable."), 404
        if resource_type == "project" and action == "interest" and (
            target["project_status"] != "Active"
            or (
                target["application_deadline"]
                and target["application_deadline"] < date.today().isoformat()
            )
        ):
            connection.rollback()
            return jsonify(error="This project is no longer accepting interest."), 409
        current = connection.execute(
            f"SELECT 1 FROM {table} WHERE {foreign_key} = ? AND user_id = ?",
            (resource_id, user["id"]),
        ).fetchone()
        if current:
            connection.execute(
                f"DELETE FROM {table} WHERE {foreign_key} = ? AND user_id = ?",
                (resource_id, user["id"]),
            )
            active = False
        elif action == "support":
            connection.execute(
                f"INSERT INTO {table} ({foreign_key}, user_id, reaction, created_at) "
                "VALUES (?, ?, 'Support', ?)",
                (resource_id, user["id"], utc_text()),
            )
            active = True
        else:
            connection.execute(
                f"INSERT INTO {table} ({foreign_key}, user_id, created_at) VALUES (?, ?, ?)",
                (resource_id, user["id"], utc_text()),
            )
            active = True
        if action == "interest" and active:
            create_notification(
                connection,
                target["owner_id"],
                user,
                "interest",
                resource_type,
                resource_id,
                user["full_name"] + " is interested in " + target["title"] + ".",
            )
        connection.commit()
    except sqlite3.IntegrityError:
        connection.rollback()
        return jsonify(error="This interaction is already recorded."), 409
    except sqlite3.Error:
        connection.rollback()
        raise
    count = connection.execute(
        f"SELECT COUNT(*) FROM {table} WHERE {foreign_key} = ?",
        (resource_id,),
    ).fetchone()[0]
    return jsonify(active=active, count=count, action=action)


@app.post("/api/ideas/<submission_id>/interest")
def toggle_idea_interest(submission_id):
    result = toggle_opportunity_interaction("idea", submission_id, "interest")
    if isinstance(result, tuple) or result.status_code >= 400:
        return result
    payload = result.get_json()
    return jsonify(interested=payload["active"], interestCount=payload["count"])


@app.post("/api/ideas/<submission_id>/bookmark")
def toggle_idea_bookmark(submission_id):
    result = toggle_opportunity_interaction("idea", submission_id, "bookmark")
    if isinstance(result, tuple) or result.status_code >= 400:
        return result
    return jsonify(bookmarked=result.get_json()["active"])


@app.get("/api/ideas/<submission_id>/comments")
def list_idea_comments(submission_id):
    _user, error = require_idea_wall_user()
    if error:
        return error
    connection = get_db()
    if visible_idea(connection, submission_id) is None:
        return jsonify(error="Idea unavailable."), 404
    rows = connection.execute(
        """
        SELECT c.id, c.body, c.parent_comment_id, c.created_at, u.full_name
        FROM idea_comments c JOIN users u ON u.id = c.user_id
        WHERE c.submission_id = ?
        ORDER BY c.created_at, c.id
        """,
        (submission_id,),
    ).fetchall()
    return jsonify(
        comments=[
            {
                "id": row["id"],
                "body": row["body"],
                "parentCommentId": row["parent_comment_id"],
                "createdAt": row["created_at"],
                "authorName": row["full_name"],
            }
            for row in rows
        ]
    )


@app.post("/api/ideas/<submission_id>/comments")
def create_idea_comment(submission_id):
    user, error = require_idea_wall_user()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    body = str(data.get("body", "")).strip()
    raw_parent_comment_id = data.get("parentCommentId")
    if raw_parent_comment_id is None:
        parent_comment_id = None
    elif isinstance(raw_parent_comment_id, str):
        parent_comment_id = raw_parent_comment_id.strip() or None
    else:
        return jsonify(error="Reply target must be a comment ID."), 400
    if not 2 <= len(body) <= 1000:
        return jsonify(error="Comments must be between 2 and 1,000 characters."), 400
    connection = get_db()
    idea = connection.execute(
        """
        SELECT submitter_user_id, title FROM submissions
        WHERE id = ? AND status = 'Approved' AND visibility = 'University'
        """,
        (submission_id,),
    ).fetchone()
    if idea is None:
        return jsonify(error="Idea unavailable."), 404
    recipient_id = idea["submitter_user_id"]
    if parent_comment_id:
        parent = connection.execute(
            """
            SELECT user_id FROM idea_comments
            WHERE id = ? AND submission_id = ?
            """,
            (parent_comment_id, submission_id),
        ).fetchone()
        if parent is None:
            return jsonify(error="Reply target unavailable for this idea."), 404
        recipient_id = parent["user_id"]
    comment_id = uuid.uuid4().hex
    connection.execute(
        """
        INSERT INTO idea_comments (
            id, submission_id, user_id, body, parent_comment_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (comment_id, submission_id, user["id"], body, parent_comment_id, utc_text()),
    )
    create_notification(
        connection,
        recipient_id,
        user,
        "comment_reply" if parent_comment_id else "comment",
        "idea",
        submission_id,
        user["full_name"]
        + (" replied to your comment on " if parent_comment_id else " commented on ")
        + idea["title"]
        + ".",
    )
    connection.commit()
    return jsonify(message="Comment added.", id=comment_id), 201


@app.post("/api/coordinator/idea-submissions/<submission_id>/decision")
def decide_universal_submission(submission_id):
    coordinator, error = require_coordinator()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", "")).strip()
    note = str(data.get("note", "")).strip()
    if decision not in {"Needs information", "Approved", "Declined"}:
        return jsonify(error="Choose a valid submission decision."), 400
    if decision in {"Needs information", "Declined"} and not 3 <= len(note) <= 1000:
        return jsonify(error="Add feedback between 3 and 1,000 characters."), 400
    if decision == "Approved" and len(note) > 1000:
        return jsonify(error="Review notes must be 1,000 characters or fewer."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        submission = connection.execute(
            "SELECT submitter_user_id, status FROM submissions WHERE id = ?",
            (submission_id,),
        ).fetchone()
        if submission is None:
            connection.rollback()
            return jsonify(error="Submission unavailable."), 404
        if submission["submitter_user_id"] == coordinator["id"]:
            connection.rollback()
            return jsonify(error="You cannot review your own submission."), 403
        if submission["status"] not in {"Submitted", "Needs information"}:
            connection.rollback()
            return jsonify(error="This submission is no longer awaiting review."), 409
        connection.execute(
            """
            UPDATE submissions SET status = ?, review_note = ?, reviewed_by_user_id = ?,
                reviewed_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (decision, note or None, coordinator["id"], utc_text(), utc_text(), submission_id),
        )
        create_notification(
            connection,
            submission["submitter_user_id"],
            coordinator,
            "submission_review",
            "idea",
            submission_id,
            "Your idea submission was " + decision.lower() + ".",
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Submission review saved.", status=decision)


@app.post("/api/coordinator/idea-submissions/<submission_id>/convert")
def convert_universal_submission(submission_id):
    coordinator, error = require_coordinator()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    short_name = str(data.get("shortName", "")).strip()
    title = str(data.get("title", "")).strip()
    source = str(data.get("source", "")).strip()
    description = str(data.get("description", "")).strip()
    impact = str(data.get("impact", "")).strip()
    stage = str(data.get("stage", "Problem discovery")).strip()
    try:
        skills = parse_skills(data.get("skillsRequired"))
        capacity = int(data.get("capacity", 4))
    except (ValueError, TypeError):
        return jsonify(error="Enter valid skills and team size."), 400
    if not short_name or len(short_name) > 32:
        return jsonify(error="Enter a short name (32 characters max)."), 400
    if any(not value or len(value) > 500 for value in (title, source, description, impact, stage)):
        return jsonify(error="Complete all challenge details (500 characters max per field)."), 400
    if not skills or capacity < 2 or capacity > 8:
        return jsonify(error="Add required skills and a team size between 2 and 8."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        submission = connection.execute(
            """
            SELECT submitter_user_id, submitter_role, status, converted_project_id,
                category, problem, proposed_approach, expected_outcomes, beneficiaries,
                duration_estimate, resources_required, preferred_collaborators
            FROM submissions WHERE id = ?
            """,
            (submission_id,),
        ).fetchone()
        if submission is None:
            connection.rollback()
            return jsonify(error="Submission unavailable."), 404
        if submission["status"] != "Approved" or submission["converted_project_id"]:
            connection.rollback()
            return jsonify(error="Only approved, unconverted submissions can become challenges."), 409

        project_id = "project-" + uuid.uuid4().hex
        now = utc_text()
        owner_user_id = (
            submission["submitter_user_id"]
            if submission["submitter_role"] == "partner"
            else None
        )
        connection.execute(
            """
            INSERT INTO projects (
                id, short_name, university_id, owner_user_id, title, source, description,
                impact, skills_required_json, stage, capacity, members_json, created_at,
                submission_status, published_at, project_status, coordinator_user_id,
                opportunity_type, problem, objectives, expected_outcomes, eligibility,
                duration_estimate, resources_required, roles_available_json
            ) VALUES (?, ?, 'strathmore', ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?,
                'Published', ?, 'Active', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                short_name,
                owner_user_id,
                title,
                source,
                description,
                impact,
                json.dumps(skills),
                stage,
                capacity,
                now,
                now,
                coordinator["id"],
                submission["category"],
                submission["problem"],
                submission["proposed_approach"],
                submission["expected_outcomes"],
                submission["beneficiaries"],
                submission["duration_estimate"],
                submission["resources_required"],
                json.dumps(
                    [
                        item.strip()
                        for item in submission["preferred_collaborators"].split(",")
                        if item.strip()
                    ]
                ),
            ),
        )
        connection.execute(
            "UPDATE projects SET template_key = ? WHERE id = ?",
            (
                template_key_for_opportunity_type(submission["category"]),
                project_id,
            ),
        )
        connection.execute(
            """
            UPDATE submissions SET status = 'Converted', converted_project_id = ?,
                reviewed_by_user_id = ?, reviewed_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (project_id, coordinator["id"], now, now, submission_id),
        )
        create_notification(
            connection,
            submission["submitter_user_id"],
            coordinator,
            "opportunity_published",
            "project",
            project_id,
            "Your idea was published as " + title + ".",
        )
        notify_matching_students(
            connection, coordinator, get_project_row(connection, project_id)
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Submission published as a challenge.", projectId=project_id), 201


@app.post("/api/applications")
def create_application():
    user, error = require_student()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    project_id = str(data.get("projectId", "")).strip()
    motivation = str(data.get("motivation", "")).strip()
    try:
        skills = parse_skills(data.get("skills"))
    except ValueError as validation_error:
        return jsonify(error=str(validation_error)), 400
    if (
        not project_id
        or not skills
        or len(motivation) > 4000
        or not 150 <= len(motivation.split()) <= 250
    ):
        return jsonify(error="Add skills and a 150–250 word letter covering your skills and approach."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        project = connection.execute(
            "SELECT * FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        if project is None:
            connection.rollback()
            return jsonify(error="Project unavailable."), 404
        if project["submission_status"] != "Published":
            connection.rollback()
            return jsonify(error="Challenge is not published."), 409
        if project["completed_at"] is not None or project["project_status"] != "Active":
            connection.rollback()
            return jsonify(error="Project is not accepting applications."), 409
        if project["application_deadline"] and project["application_deadline"] < date.today().isoformat():
            connection.rollback()
            return jsonify(error="The application deadline has passed."), 409
        members = json.loads(project["members_json"])
        if len(members) >= project["capacity"]:
            connection.rollback()
            return jsonify(error="Team is full."), 409
        if any(str(member.get("userId")) == str(user["id"]) for member in members):
            connection.rollback()
            return jsonify(error="You are already a member of this project."), 409
        pending_collaboration = connection.execute(
            """
            SELECT 1 FROM project_collaboration_requests
            WHERE project_id = ? AND requester_user_id = ? AND status = 'Pending'
            """,
            (project_id, user["id"]),
        ).fetchone()
        if pending_collaboration:
            connection.rollback()
            return jsonify(error="Your team request is awaiting a decision."), 409
        application_id = uuid.uuid4().hex
        now = utc_text()
        connection.execute(
            """
            INSERT INTO applications
            (id, user_id, project_id, skills_json, motivation, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'Pending', ?, ?)
            """,
            (application_id, user["id"], project_id, json.dumps(skills), motivation, now, now),
        )
        connection.execute(
            "UPDATE users SET retention_review_at = NULL WHERE id = ?",
            (user["id"],),
        )
        recipients = {
            recipient_id for recipient_id in (
                project["owner_user_id"], project["coordinator_user_id"]
            )
            if recipient_id is not None
        }
        for recipient_id in recipients:
            create_notification(
                connection, recipient_id, user, "application_received",
                "project", project_id,
                user["full_name"] + " applied to " + project["title"] + ".",
            )
        connection.commit()
    except sqlite3.IntegrityError:
        connection.rollback()
        return jsonify(error="You already applied."), 409

    return jsonify(message="Application sent.", id=application_id), 201


@app.get("/api/applications")
def list_my_applications():
    user, error = require_student()
    if error:
        return error
    rows = get_db().execute(
        """
        SELECT a.*, p.title AS project_title
        FROM applications a JOIN projects p ON p.id = a.project_id
        WHERE a.user_id = ? ORDER BY a.created_at DESC
        """,
        (user["id"],),
    ).fetchall()
    return jsonify(applications=[application_from_row(row) for row in rows])


@app.delete("/api/applications/<application_id>")
def withdraw_application(application_id):
    user, error = require_student()
    if error:
        return error

    connection = get_db()
    application = connection.execute(
        "SELECT status, project_id FROM applications WHERE id = ? AND user_id = ?",
        (application_id, user["id"]),
    ).fetchone()
    if application is None:
        return jsonify(error="Application unavailable."), 404
    if application["status"] != "Pending":
        return jsonify(error="Accepted applications cannot be withdrawn."), 409

    connection.execute(
        "DELETE FROM applications WHERE id = ?",
        (application_id,),
    )
    connection.execute(
        "UPDATE users SET retention_review_at = NULL WHERE id = ?",
        (user["id"],),
    )
    connection.commit()
    return jsonify(message="Application withdrawn.")


@app.get("/api/solutions")
def list_my_solutions():
    user, error = require_student()
    if error:
        return error
    rows = get_db().execute(
        """
        SELECT s.*, p.short_name AS project_short_name, p.title AS project_title
        FROM solutions s JOIN projects p ON p.id = s.project_id
        WHERE s.user_id = ? ORDER BY s.created_at DESC
        """,
        (user["id"],),
    ).fetchall()
    return jsonify(solutions=[solution_from_row(row) for row in rows])


@app.post("/api/solutions")
def create_solution():
    user, error = require_student()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    project_id = str(data.get("projectId", "")).strip()
    title = str(data.get("title", "")).strip()
    description = str(data.get("description", "")).strip()
    if not project_id or len(title) < 3 or len(title) > 100:
        return jsonify(error="Add a solution title (3–100 characters)."), 400
    if len(description) < 20 or len(description) > 2000:
        return jsonify(error="Describe your solution in 20–2,000 characters."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        application = connection.execute(
            "SELECT status FROM applications WHERE project_id = ? AND user_id = ?",
            (project_id, user["id"]),
        ).fetchone()
        if application is None or application["status"] != "Approved":
            connection.rollback()
            return jsonify(error="Coordinator approval is required before offering a solution."), 403
        project = connection.execute(
            "SELECT owner_user_id, completed_at, project_status, submission_status FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        if project is None or project["owner_user_id"] is None:
            connection.rollback()
            return jsonify(error="This project is not accepting solution proposals."), 404
        if (project["completed_at"] is not None or project["project_status"] != "Active"
                or project["submission_status"] != "Published"):
            connection.rollback()
            return jsonify(error="Project is not accepting solutions."), 409
        now = utc_text()
        solution_id = uuid.uuid4().hex
        connection.execute(
            """
            INSERT INTO solutions
            (id, project_id, user_id, title, description, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'Pending', ?, ?)
            """,
            (solution_id, project_id, user["id"], title, description, now, now),
        )
        connection.execute(
            "UPDATE users SET retention_review_at = NULL WHERE id = ?",
            (user["id"],),
        )
        connection.commit()
    except sqlite3.IntegrityError:
        connection.rollback()
        return jsonify(error="You already submitted a solution to this project."), 409
    return jsonify(message="Solution submitted.", id=solution_id), 201


@app.get("/api/partner/solutions")
def list_partner_solutions():
    user, error = require_partner()
    if error:
        return error
    connection = get_db()
    claim_legacy_partner_projects(user, connection)
    rows = connection.execute(
        """
        SELECT s.*, p.short_name AS project_short_name, p.title AS project_title
        FROM solutions s
        JOIN projects p ON p.id = s.project_id
        WHERE p.owner_user_id = ?
        ORDER BY CASE s.status WHEN 'Pending' THEN 0 ELSE 1 END, s.created_at DESC
        """,
        (user["id"],),
    ).fetchall()
    return jsonify(solutions=[solution_from_row(row, include_submitter=True) for row in rows])


@app.post("/api/partner/solutions/<solution_id>/decision")
def decide_partner_solution(solution_id):
    user, error = require_partner()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", ""))
    if decision not in {"Accepted", "Declined"}:
        return jsonify(error="Choose Accept or Decline."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        solution = connection.execute(
            """
            SELECT s.id, s.status, s.user_id, s.project_id, s.title,
                p.title AS project_title
            FROM solutions s
            JOIN projects p ON p.id = s.project_id
            WHERE s.id = ? AND p.owner_user_id = ?
            """,
            (solution_id, user["id"]),
        ).fetchone()
        if solution is None:
            connection.rollback()
            return jsonify(error="Solution not found."), 404
        if solution["status"] != "Pending":
            connection.rollback()
            return jsonify(error="This solution has already been reviewed."), 409
        connection.execute(
            "UPDATE solutions SET status = ?, updated_at = ? WHERE id = ?",
            (decision, utc_text(), solution_id),
        )
        if decision == "Accepted" and solution["user_id"] is not None:
            record_student_contribution(
                connection, solution["user_id"], solution["project_id"],
                "solution", "Partner-accepted solution: " + solution["title"],
                "The project partner accepted this solution proposal.",
                "solution", solution_id, verification_status="Verified",
                verified_by_user_id=user["id"],
            )
            award_achievement(
                connection, solution["user_id"], "problem_solver",
                "solution", solution_id,
                "Partner accepted a solution for " + solution["project_title"] + ".",
                solution["project_id"],
            )
            create_notification(
                connection, solution["user_id"], user, "solution_accepted",
                "solution", solution_id,
                "The partner accepted your solution for " + solution["project_title"] + ".",
            )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Solution decision saved.", status=decision), 200


@app.get("/api/coordinator/applications")
def list_coordinator_applications():
    _user, error = require_coordinator()
    if error:
        return error
    rows = get_db().execute(
        """
        SELECT a.*, p.title AS project_title, u.full_name, u.email, u.admission_number,
               u.faculty, u.programme, u.skills_json AS profile_skills_json,
               u.retention_review_at
        FROM applications a
        JOIN projects p ON p.id = a.project_id
        JOIN users u ON u.id = a.user_id
        WHERE a.status = 'Pending' ORDER BY a.created_at
        """
    ).fetchall()
    return jsonify(applications=[application_from_row(row, include_profile=True) for row in rows])


@app.post("/api/coordinator/applications/<application_id>/decision")
def decide_application(application_id):
    coordinator, error = require_coordinator()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", ""))
    if decision not in {"Approved", "Not selected"}:
        return jsonify(error="Choose a decision."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        application = connection.execute(
            """
            SELECT a.*, u.full_name FROM applications a
            JOIN users u ON u.id = a.user_id WHERE a.id = ?
            """,
            (application_id,),
        ).fetchone()
        if application is None or application["status"] != "Pending":
            connection.rollback()
            return jsonify(error="Application is no longer pending."), 409
        if decision == "Approved":
            project = connection.execute(
                "SELECT * FROM projects WHERE id = ?",
                (application["project_id"],),
            ).fetchone()
            if project["project_status"] != "Active" or project["completed_at"] is not None:
                connection.rollback()
                return jsonify(error="Project is not accepting team members."), 409
            members = json.loads(project["members_json"])
            first_student_member = not any(member.get("userId") is not None for member in members)
            existing_student_ids = [
                member["userId"] for member in members if member.get("userId") is not None
            ]
            if len(members) >= project["capacity"]:
                connection.rollback()
                return jsonify(error="Team is full."), 409
            members.append(
                {
                    "name": application["full_name"],
                    "focus": ", ".join(json.loads(application["skills_json"])),
                    "userId": application["user_id"],
                }
            )
            connection.execute(
                "UPDATE projects SET members_json = ? WHERE id = ?",
                (json.dumps(members), project["id"]),
            )
        connection.execute(
            "UPDATE applications SET status = ?, updated_at = ?, reviewed_by_user_id = ? WHERE id = ?",
            (decision, utc_text(), coordinator["id"], application_id),
        )
        if decision == "Approved":
            ensure_project_milestones(connection, application["project_id"])
            if first_student_member:
                template_key = template_key_for_opportunity_type(project["opportunity_type"])
                connection.execute(
                    "UPDATE projects SET template_key = ? WHERE id = ?",
                    (template_key, application["project_id"]),
                )
                apply_project_template_milestones(
                    connection,
                    application["project_id"],
                    template_key,
                )
            record_project_activity(
                connection,
                application["project_id"],
                coordinator["id"],
                "team_member_accepted",
                application["full_name"] + " joined the project team.",
                "project",
                application["project_id"],
            )
            record_student_contribution(
                connection,
                application["user_id"],
                application["project_id"],
                "team_participation",
                "Joined a project team",
                "Coordinator approved the project application.",
                "application",
                application_id,
                scope="Team",
                verification_status="Verified",
                verified_by_user_id=coordinator["id"],
            )
            award_achievement(
                connection, application["user_id"], "team_player",
                "application", application_id,
                "Accepted into " + project["title"] + ".",
                application["project_id"],
            )
            award_achievement(
                connection, application["user_id"], "opportunity_explorer",
                "application", application_id,
                "Joined " + project["title"] + " through an approved application.",
                application["project_id"],
            )
            for existing_user_id in existing_student_ids:
                record_student_contribution(
                    connection, existing_user_id, application["project_id"],
                    "team_connection", "Welcomed a new teammate",
                    application["full_name"] + " joined the project team.",
                    "application", application_id, scope="Team",
                    verification_status="Verified",
                    verified_by_user_id=coordinator["id"],
                )
                award_achievement(
                    connection, existing_user_id, "connector",
                    "application", application_id,
                    "Helped form the team for " + project["title"] + ".",
                    application["project_id"],
                )
            create_notification(
                connection,
                application["user_id"],
                coordinator,
                "application_decision",
                "project",
                application["project_id"],
                "Your application to " + project["title"] + " was approved.",
            )
        else:
            create_notification(
                connection,
                application["user_id"],
                coordinator,
                "application_decision",
                "project",
                application["project_id"],
                "Your application was not selected for this project.",
            )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Application decision saved.", status=decision), 200


def project_member_ids(project):
    return {
        str(member.get("userId"))
        for member in json.loads(project["members_json"])
        if member.get("userId") is not None
    }


def project_user_is_member(connection, project, user_id):
    if str(user_id) in project_member_ids(project):
        return True
    application = connection.execute(
        """
        SELECT 1 FROM applications
        WHERE project_id = ? AND user_id = ? AND status = 'Approved'
        """,
        (project["id"], user_id),
    ).fetchone()
    if application:
        return True
    request_row = connection.execute(
        """
        SELECT 1 FROM project_collaboration_requests
        WHERE project_id = ? AND requester_user_id = ? AND status = 'Accepted'
        """,
        (project["id"], user_id),
    ).fetchone()
    return request_row is not None


def require_project_context(project_id, write=False, allow_partner=False):
    user = get_user()
    if user is None:
        return None, None, (jsonify(error="Sign in to access this project."), 401)
    role = session.get("active_role")
    connection = get_db()
    project = connection.execute(
        "SELECT * FROM projects WHERE id = ?",
        (project_id,),
    ).fetchone()
    if project is None:
        return None, None, (jsonify(error="Project unavailable."), 404)

    authorized = (
        role == "coordinator"
        or (
            role == "faculty"
            and faculty_assigned_to_project(connection, project_id, user["id"])
        )
        or (
            role == "student"
            and project_user_is_member(connection, project, user["id"])
        )
        or (
            role == "partner"
            and allow_partner
            and project["owner_user_id"] == user["id"]
        )
    )
    if not authorized:
        return None, None, (jsonify(error="Project access requires approved membership."), 403)
    if write and role == "partner":
        return None, None, (jsonify(error="Partner accounts have read-only project access."), 403)
    if write and (
        project["project_status"] != "Active"
        or project["submission_status"] != "Published"
    ):
        return None, None, (jsonify(error="This project is not accepting workspace updates."), 409)
    return user, project, None


def record_project_activity(
    connection, project_id, actor_id, event_type, summary, resource_type=None, resource_id=None
):
    connection.execute(
        """
        INSERT INTO project_activity (
            project_id, actor_user_id, event_type, resource_type, resource_id, summary, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            project_id,
            actor_id,
            event_type,
            resource_type,
            resource_id,
            summary,
            utc_text(),
        ),
    )


def get_project_row(connection, project_id):
    return connection.execute(
        "SELECT * FROM projects WHERE id = ?",
        (project_id,),
    ).fetchone()


def notify_project_members(
    connection, project, actor, kind, resource_type, resource_id, message
):
    recipient_ids = project_member_ids(project)
    if project["coordinator_user_id"] is not None:
        recipient_ids.add(str(project["coordinator_user_id"]))
    recipient_ids.update(
        str(row["faculty_user_id"])
        for row in connection.execute(
            """
            SELECT faculty_user_id FROM project_supervisors
            WHERE project_id = ? AND removed_at IS NULL
            """,
            (project["id"],),
        ).fetchall()
    )
    for recipient_id in recipient_ids:
        create_notification(
            connection,
            int(recipient_id),
            actor,
            kind,
            resource_type,
            resource_id,
            message,
        )


def launchpad_project_data(connection, project):
    milestones = [
        {
            "id": row["id"], "title": row["title"], "position": row["position"],
            "status": row["status"], "reviewStatus": row["review_status"],
            "reviewNote": row["review_note"], "reviewRequestedAt": row["review_requested_at"],
            "reviewedAt": row["reviewed_at"],
        }
        for row in connection.execute(
            """
            SELECT id, title, position, status, review_status, review_note,
                review_requested_at, reviewed_at
            FROM project_milestones WHERE project_id = ? ORDER BY position
            """,
            (project["id"],),
        )
    ]
    members = []
    for member in json.loads(project["members_json"]):
        members.append({
            "userId": member.get("userId"),
            "name": member.get("name", "Project member"),
            "focus": member.get("focus", ""),
        })
    for row in connection.execute(
        """
        SELECT u.id, u.full_name, a.skills_json
        FROM applications a JOIN users u ON u.id = a.user_id
        WHERE a.project_id = ? AND a.status = 'Approved'
        """,
        (project["id"],),
    ):
        if all(str(member["userId"]) != str(row["id"]) for member in members):
            skills = json.loads(row["skills_json"])
            members.append({
                "userId": row["id"],
                "name": row["full_name"],
                "focus": ", ".join(skills),
            })

    tasks = [
        {
            "id": row["id"],
            "title": row["title"],
            "description": row["description"],
            "status": row["status"],
            "priority": row["priority"],
            "assigneeUserId": row["assignee_user_id"],
            "assigneeName": row["assignee_name"],
            "createdByUserId": row["created_by_user_id"],
            "deadline": row["deadline"],
            "createdAt": row["created_at"],
            "comments": [
                dict(comment)
                for comment in connection.execute(
                    """
                    SELECT c.id, c.user_id AS userId, u.full_name AS author,
                        c.parent_comment_id AS parentCommentId, c.body, c.created_at AS createdAt
                    FROM project_task_comments c LEFT JOIN users u ON u.id = c.user_id
                    WHERE c.task_id = ? ORDER BY c.created_at
                    """,
                    (row["id"],),
                )
            ],
        }
        for row in connection.execute(
            """
            SELECT t.*, u.full_name AS assignee_name
            FROM project_tasks t LEFT JOIN users u ON u.id = t.assignee_user_id
            WHERE t.project_id = ? ORDER BY t.created_at DESC
            """,
            (project["id"],),
        )
    ]
    discussions = [
        {
            "id": row["id"],
            "userId": row["user_id"],
            "author": row["author"] or "Former member",
            "parentPostId": row["parent_post_id"],
            "type": row["post_type"],
            "title": row["title"],
            "body": row["body"],
            "createdAt": row["created_at"],
        }
        for row in connection.execute(
            """
            SELECT d.*, u.full_name AS author FROM project_discussion_posts d
            LEFT JOIN users u ON u.id = d.user_id
            WHERE d.project_id = ? ORDER BY d.created_at
            """,
            (project["id"],),
        )
    ]
    documents = [
        {
            "id": row["id"],
            "name": row["original_name"],
            "contentType": row["content_type"],
            "sizeBytes": row["size_bytes"],
            "description": row["description"],
            "folderId": row["folder_id"],
            "taskId": row["task_id"],
            "milestoneId": row["milestone_id"],
            "uploadedBy": row["uploaded_by"],
            "createdAt": row["created_at"],
        }
        for row in connection.execute(
            """
            SELECT d.*, u.full_name AS uploaded_by FROM project_documents d
            LEFT JOIN users u ON u.id = d.uploaded_by_user_id
            WHERE d.project_id = ? ORDER BY d.created_at DESC
            """,
            (project["id"],),
        )
    ]
    research = [
        {
            "id": row["id"], "type": row["entry_type"], "title": row["title"],
            "content": row["content"], "url": row["url"], "authors": row["authors"],
            "year": row["publication_year"], "publisher": row["publisher"],
            "doi": row["doi"], "createdAt": row["created_at"],
        }
        for row in connection.execute(
            "SELECT * FROM project_research_entries WHERE project_id = ? ORDER BY created_at DESC",
            (project["id"],),
        )
    ]
    ideas = []
    for row in connection.execute(
        """
        SELECT i.*, u.full_name AS author,
            (SELECT COUNT(*) FROM project_brainstorm_votes v WHERE v.idea_id = i.id) AS votes
        FROM project_brainstorm_ideas i LEFT JOIN users u ON u.id = i.created_by_user_id
        WHERE i.project_id = ? ORDER BY i.is_promising DESC, i.created_at DESC
        """,
        (project["id"],),
    ):
        ideas.append({
            "id": row["id"], "title": row["title"], "description": row["description"],
            "category": row["category"], "promising": bool(row["is_promising"]),
            "convertedTaskId": row["converted_task_id"], "author": row["author"] or "Former member",
            "votes": row["votes"],
            "voted": connection.execute(
                "SELECT 1 FROM project_brainstorm_votes WHERE idea_id = ? AND user_id = ?",
                (row["id"], session.get("user_id")),
            ).fetchone() is not None,
            "comments": [
                dict(comment)
                for comment in connection.execute(
                    """
                    SELECT c.id, c.user_id AS userId, u.full_name AS author,
                        c.parent_comment_id AS parentCommentId, c.body, c.created_at AS createdAt
                    FROM project_brainstorm_comments c LEFT JOIN users u ON u.id = c.user_id
                    WHERE c.idea_id = ? ORDER BY c.created_at
                    """,
                    (row["id"],),
                )
            ],
        })

    settings = connection.execute(
        "SELECT currency, estimated_amount_minor FROM project_budget_settings WHERE project_id = ?",
        (project["id"],),
    ).fetchone()
    expenses = [
        {
            "id": row["id"], "type": row["entry_type"], "category": row["category"],
            "description": row["description"], "amountMinor": row["amount_minor"],
            "currency": row["currency"], "fundingSource": row["funding_source"],
            "date": row["expense_date"], "contributor": row["contributor"],
        }
        for row in connection.execute(
            """
            SELECT b.*, u.full_name AS contributor FROM project_budget_entries b
            LEFT JOIN users u ON u.id = b.contributor_user_id
            WHERE b.project_id = ? ORDER BY b.expense_date DESC, b.created_at DESC
            """,
            (project["id"],),
        )
    ]
    meetings = [
        {
            "id": row["id"], "title": row["title"], "agenda": row["agenda"],
            "scheduledAt": row["scheduled_at"],
            "attendeeIds": json.loads(row["attendee_ids_json"]),
            "minutes": row["minutes"], "decisions": row["decisions"],
            "actions": [
                task_id for task_id, in connection.execute(
                    "SELECT task_id FROM project_meeting_actions WHERE meeting_id = ?",
                    (row["id"],),
                )
            ],
        }
        for row in connection.execute(
            "SELECT * FROM project_meetings WHERE project_id = ? ORDER BY scheduled_at",
            (project["id"],),
        )
    ]
    evidence = [
        {
            "id": row["id"], "milestoneId": row["milestone_id"],
            "documentId": row["document_id"], "revision": row["revision"],
            "evidence": row["evidence"], "status": row["status"],
            "feedback": row["feedback"], "submittedAt": row["submitted_at"],
            "submittedBy": row["submitted_by"],
        }
        for row in connection.execute(
            """
            SELECT e.*, u.full_name AS submitted_by
            FROM project_milestone_evidence e LEFT JOIN users u ON u.id = e.submitted_by_user_id
            WHERE e.project_id = ? ORDER BY e.milestone_id, e.revision DESC
            """,
            (project["id"],),
        )
    ]
    deliverables = [
        {
            "id": row["id"], "documentId": row["document_id"],
            "type": row["deliverable_type"], "title": row["title"],
            "description": row["description"], "final": bool(row["is_final"]),
            "status": row["status"], "feedback": row["feedback"],
            "portfolioShareable": bool(row["portfolio_shareable"]),
            "submittedAt": row["submitted_at"], "submittedBy": row["submitted_by"],
            "history": [
                {
                    "revision": history["revision"],
                    "documentId": history["document_id"],
                    "title": history["title"],
                    "description": history["description"],
                    "status": history["status"],
                    "feedback": history["feedback"],
                    "submittedAt": history["submitted_at"],
                    "reviewedAt": history["reviewed_at"],
                    "recordedAt": history["recorded_at"],
                }
                for history in connection.execute(
                    """
                    SELECT revision, document_id, title, description, status, feedback,
                        submitted_at, reviewed_at, recorded_at
                    FROM project_deliverable_history
                    WHERE deliverable_id = ? ORDER BY revision DESC
                    """,
                    (row["id"],),
                )
            ],
        }
        for row in connection.execute(
            """
            SELECT d.*, u.full_name AS submitted_by
            FROM project_deliverables d LEFT JOIN users u ON u.id = d.submitted_by_user_id
            WHERE d.project_id = ? ORDER BY d.submitted_at DESC
            """,
            (project["id"],),
        )
    ]
    activity = [
        {
            "id": row["id"], "actor": row["actor"] or "System",
            "type": row["event_type"], "resourceType": row["resource_type"],
            "resourceId": row["resource_id"], "summary": row["summary"],
            "createdAt": row["created_at"],
        }
        for row in connection.execute(
            """
            SELECT a.*, u.full_name AS actor FROM project_activity a
            LEFT JOIN users u ON u.id = a.actor_user_id
            WHERE a.project_id = ? ORDER BY a.created_at DESC, a.id DESC LIMIT 100
            """,
            (project["id"],),
        )
    ]
    supervision = [
        {
            "id": row["id"],
            "type": row["log_type"],
            "summary": row["summary"],
            "recommendations": row["recommendations"],
            "requiredActions": row["required_actions"],
            "createdAt": row["created_at"],
        }
        for row in connection.execute(
            """
            SELECT id, log_type, summary, recommendations, required_actions, created_at
            FROM supervision_logs
            WHERE project_id = ? AND is_private = 0 AND partner_visible = 0
            ORDER BY created_at DESC LIMIT 20
            """,
            (project["id"],),
        )
    ]
    return {
        "project": {
            **project_from_row(project),
            "members": members,
            "templateKey": project["template_key"],
            "startDate": project["start_date"],
            "endDate": project["end_date"],
            "milestones": milestones,
        },
        "tasks": tasks,
        "discussions": discussions,
        "documents": documents,
        "folders": [
            {"id": row["id"], "name": row["name"], "parentId": row["parent_folder_id"]}
            for row in connection.execute(
                "SELECT * FROM project_document_folders WHERE project_id = ? ORDER BY name",
                (project["id"],),
            )
        ],
        "research": research,
        "ideas": ideas,
        "budget": {
            "currency": settings["currency"] if settings else "KES",
            "estimatedAmountMinor": settings["estimated_amount_minor"] if settings else 0,
            "entries": expenses,
        },
        "meetings": meetings,
        "evidence": evidence,
        "deliverables": deliverables,
        "supervision": supervision,
        "activity": activity,
        "templates": [
            {
                "id": row["id"], "name": row["name"], "projectType": row["project_type"],
                "milestones": json.loads(row["milestones_json"]),
                "tools": json.loads(row["tools_json"]),
                "deliverables": json.loads(row["deliverables_json"]),
            }
            for row in connection.execute("SELECT * FROM project_templates ORDER BY name")
        ],
    }


@app.get("/api/projects/<project_id>/launchpad")
def project_launchpad(project_id):
    _user, project, error = require_project_context(project_id)
    if error:
        return error
    return jsonify(launchpad=launchpad_project_data(get_db(), project))


def valid_project_assignee(connection, project, assignee_id):
    if assignee_id in (None, ""):
        return None
    try:
        assignee_id = int(assignee_id)
    except (TypeError, ValueError):
        raise ValueError("Choose a valid project teammate.")
    if not project_user_is_member(connection, project, assignee_id):
        raise ValueError("Tasks can only be assigned to project teammates.")
    return assignee_id


def validate_project_task(connection, project, data, existing=None):
    existing = existing or {}
    def previous(key, default=""):
        if existing is None:
            return default
        try:
            return existing[key]
        except (KeyError, IndexError):
            return default

    title = str(data.get("title", previous("title"))).strip()
    description = str(data.get("description", previous("description"))).strip()
    status = str(data.get("status", previous("status", "To Do"))).strip()
    priority = str(data.get("priority", previous("priority", "Normal"))).strip()
    deadline_value = data.get("deadline", previous("deadline"))
    deadline = str(deadline_value or "").strip() or None
    assignee_id = data.get("assigneeUserId", previous("assignee_user_id"))
    if not 3 <= len(title) <= 160:
        raise ValueError("Task titles must be 3–160 characters.")
    if len(description) > 4000:
        raise ValueError("Task descriptions must be 4,000 characters or fewer.")
    if status not in {"Backlog", "To Do", "In Progress", "Under Review", "Completed"}:
        raise ValueError("Choose a valid task status.")
    if priority not in {"Low", "Normal", "High", "Urgent"}:
        raise ValueError("Choose a valid task priority.")
    if deadline:
        try:
            date.fromisoformat(deadline[:10])
        except ValueError:
            raise ValueError("Enter a valid task deadline.")
    return title, description, status, priority, valid_project_assignee(
        connection, project, assignee_id
    ), deadline


@app.post("/api/projects/<project_id>/tasks")
def create_project_task(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    connection = get_db()
    try:
        title, description, status, priority, assignee_id, deadline = validate_project_task(
            connection, project, data
        )
    except ValueError as validation_error:
        return jsonify(error=str(validation_error)), 400
    if status == "Completed":
        return jsonify(error="Create the task first, then record its completion from the project board."), 400
    task_id = uuid.uuid4().hex
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO project_tasks (
                id, project_id, title, description, status, priority, assignee_user_id,
                created_by_user_id, deadline, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (task_id, project_id, title, description, status, priority, assignee_id,
             user["id"], deadline, now, now),
        )
        summary = user["full_name"] + " created task: " + title
        record_project_activity(connection, project_id, user["id"], "task_created", summary, "task", task_id)
        notify_project_members(connection, project, user, "task_created", "task", task_id, summary)
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(id=task_id, message="Task created."), 201


@app.patch("/api/projects/<project_id>/tasks/<task_id>")
def update_project_task(project_id, task_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    connection = get_db()
    task = connection.execute(
        "SELECT * FROM project_tasks WHERE id = ? AND project_id = ?",
        (task_id, project_id),
    ).fetchone()
    if task is None:
        return jsonify(error="Task unavailable."), 404
    try:
        values = validate_project_task(connection, project, request.get_json(silent=True) or {}, task)
    except ValueError as validation_error:
        return jsonify(error=str(validation_error)), 400
    title, description, status, priority, assignee_id, deadline = values
    now = utc_text()
    completed_transition = task["status"] != "Completed" and status == "Completed"
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            UPDATE project_tasks SET title = ?, description = ?, status = ?, priority = ?,
                assignee_user_id = ?, deadline = ?, updated_at = ?, completed_by_user_id = ?
            WHERE id = ? AND project_id = ?
            """,
            (
                title, description, status, priority, assignee_id, deadline, now,
                user["id"] if completed_transition else (
                    task["completed_by_user_id"] if status == "Completed" else None
                ),
                task_id, project_id,
            ),
        )
        if (
            completed_transition
            and session.get("active_role") == "student"
            and assignee_id == user["id"]
        ):
            record_student_contribution(
                connection, user["id"], project_id, "task_completion",
                "Completed task: " + title,
                "Recorded completion of an assigned project task.",
                "task", task_id,
            )
            award_achievement(
                connection, user["id"], "task_master", "task", task_id,
                "Completed the assigned task: " + title + ".", project_id,
            )
            if deadline and now[:10] <= deadline[:10]:
                award_achievement(
                    connection, user["id"], "deadline_champion", "task", task_id,
                    "Completed " + title + " by its recorded deadline.", project_id,
                )
        summary = user["full_name"] + " updated task: " + title
        record_project_activity(connection, project_id, user["id"], "task_updated", summary, "task", task_id)
        notify_project_members(connection, project, user, "task_updated", "task", task_id, summary)
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Task updated."), 200


@app.delete("/api/projects/<project_id>/tasks/<task_id>")
def delete_project_task(project_id, task_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    connection = get_db()
    task = connection.execute(
        "SELECT title, created_by_user_id FROM project_tasks WHERE id = ? AND project_id = ?",
        (task_id, project_id),
    ).fetchone()
    if task is None:
        return jsonify(error="Task unavailable."), 404
    if session.get("active_role") not in {"coordinator", "faculty"} and task["created_by_user_id"] != user["id"]:
        return jsonify(error="Only the task creator or an authorised project lead can delete it."), 403
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM project_tasks WHERE id = ? AND project_id = ?", (task_id, project_id))
        record_project_activity(
            connection, project_id, user["id"], "task_deleted",
            user["full_name"] + " deleted task: " + task["title"], "task", task_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Task deleted."), 200


@app.post("/api/projects/<project_id>/tasks/<task_id>/comments")
def create_project_task_comment(project_id, task_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    body = str(data.get("body", "")).strip()
    if not 1 <= len(body) <= 2000:
        return jsonify(error="Task comments must be 1–2,000 characters."), 400
    connection = get_db()
    if connection.execute(
        "SELECT 1 FROM project_tasks WHERE id = ? AND project_id = ?", (task_id, project_id)
    ).fetchone() is None:
        return jsonify(error="Task unavailable."), 404
    parent_id = data.get("parentCommentId") or None
    if parent_id and connection.execute(
        "SELECT 1 FROM project_task_comments WHERE id = ? AND task_id = ?",
        (parent_id, task_id),
    ).fetchone() is None:
        return jsonify(error="Parent comment unavailable for this task."), 400
    comment_id = uuid.uuid4().hex
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO project_task_comments (id, task_id, user_id, parent_comment_id, body, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (comment_id, task_id, user["id"], parent_id, body, utc_text()),
        )
        record_project_activity(
            connection, project_id, user["id"], "task_comment",
            user["full_name"] + " commented on a task.", "task", task_id,
        )
        if session.get("active_role") == "student" and len(body) >= 80:
            record_student_contribution(
                connection, user["id"], project_id, "collaboration",
                "Contributed to task discussion",
                body, "task_comment", comment_id,
            )
        notify_project_members(
            connection, project, user, "task_comment", "task", task_id,
            user["full_name"] + " added a comment to a project task.",
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(id=comment_id, message="Comment added."), 201


@app.post("/api/projects/<project_id>/discussions")
def create_project_discussion(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    post_type = str(data.get("type", "discussion")).strip()
    title = str(data.get("title", "")).strip()
    body = str(data.get("body", "")).strip()
    if post_type not in {"discussion", "announcement", "decision", "meeting_note", "comment"}:
        return jsonify(error="Choose a valid discussion type."), 400
    if post_type == "announcement" and session.get("active_role") not in {"coordinator", "faculty"}:
        return jsonify(error="Only coordinators or faculty may publish announcements."), 403
    if post_type == "comment":
        return jsonify(error="Use the reply endpoint to add a discussion reply."), 400
    if not 1 <= len(body) <= 4000 or len(title) > 160:
        return jsonify(error="Add a discussion body up to 4,000 characters and a title up to 160."), 400
    post_id = uuid.uuid4().hex
    now = utc_text()
    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO project_discussion_posts (
                id, project_id, user_id, post_type, title, body, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (post_id, project_id, user["id"], post_type, title, body, now, now),
        )
        summary = user["full_name"] + " posted in project discussions."
        record_project_activity(connection, project_id, user["id"], "discussion_post", summary, "discussion", post_id)
        notify_project_members(connection, project, user, "discussion_post", "discussion", post_id, summary)
        if session.get("active_role") == "student" and len(body) >= 80:
            record_student_contribution(
                connection, user["id"], project_id, "collaboration",
                "Contributed to project discussion", body, "discussion", post_id,
            )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(id=post_id, message="Post added."), 201


@app.post("/api/projects/<project_id>/discussions/<post_id>/replies")
def reply_project_discussion(project_id, post_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    body = str((request.get_json(silent=True) or {}).get("body", "")).strip()
    if not 1 <= len(body) <= 4000:
        return jsonify(error="Replies must be 1–4,000 characters."), 400
    connection = get_db()
    if connection.execute(
        "SELECT 1 FROM project_discussion_posts WHERE id = ? AND project_id = ?",
        (post_id, project_id),
    ).fetchone() is None:
        return jsonify(error="Discussion post unavailable."), 404
    comment_id = uuid.uuid4().hex
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO project_discussion_posts (
                id, project_id, user_id, parent_post_id, post_type, body, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'comment', ?, ?, ?)
            """,
            (comment_id, project_id, user["id"], post_id, body, now, now),
        )
        record_project_activity(
            connection, project_id, user["id"], "discussion_reply",
            user["full_name"] + " replied to a discussion.", "discussion", post_id,
        )
        if session.get("active_role") == "student" and len(body) >= 80:
            record_student_contribution(
                connection, user["id"], project_id, "collaboration",
                "Contributed to project discussion", body, "discussion_reply", comment_id,
            )
        notify_project_members(
            connection, project, user, "discussion_reply", "discussion", post_id,
            user["full_name"] + " replied to a project discussion.",
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(id=comment_id, message="Reply added."), 201


def validate_project_document(file_storage):
    original_name = secure_filename(file_storage.filename or "")
    suffix = Path(original_name).suffix.lower()
    if not original_name or suffix not in PROJECT_DOCUMENT_TYPES:
        raise ValueError("Choose a supported PDF, Office, CSV, TXT, or image file.")
    content = file_storage.stream.read(MAX_PROJECT_DOCUMENT_SIZE + 1)
    file_storage.stream.seek(0)
    if not content or len(content) > MAX_PROJECT_DOCUMENT_SIZE:
        raise ValueError("Files must be between 1 byte and 10 MB.")
    signatures = {
        ".pdf": content.startswith(b"%PDF-"),
        ".docx": content.startswith(b"PK"),
        ".xlsx": content.startswith(b"PK"),
        ".pptx": content.startswith(b"PK"),
        ".png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": content.startswith(b"\xff\xd8\xff"),
        ".jpeg": content.startswith(b"\xff\xd8\xff"),
        ".gif": content.startswith((b"GIF87a", b"GIF89a")),
        ".webp": len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP",
        ".bmp": content.startswith(b"BM"),
        ".csv": True,
        ".txt": True,
    }
    if not signatures[suffix]:
        raise ValueError("The uploaded file content does not match its file type.")
    archive_roots = {
        ".docx": "word/document.xml",
        ".xlsx": "xl/workbook.xml",
        ".pptx": "ppt/presentation.xml",
    }
    if suffix in archive_roots:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                if "[Content_Types].xml" not in archive.namelist() or archive_roots[suffix] not in archive.namelist():
                    raise ValueError("The uploaded Office document is incomplete or invalid.")
        except zipfile.BadZipFile:
            raise ValueError("The uploaded Office document is not a valid archive.")
    if suffix in {".csv", ".txt"}:
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("CSV and TXT files must be UTF-8 encoded.")
    return original_name, suffix, content


@app.post("/api/projects/<project_id>/documents")
def upload_project_document(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    upload = request.files.get("file")
    if upload is None:
        return jsonify(error="Select a document to upload."), 400
    try:
        original_name, suffix, content = validate_project_document(upload)
    except ValueError as validation_error:
        return jsonify(error=str(validation_error)), 400
    connection = get_db()
    data = request.form
    folder_id = data.get("folderId") or None
    task_id = data.get("taskId") or None
    milestone_id = data.get("milestoneId") or None
    description = str(data.get("description", "")).strip()
    if len(description) > 500:
        return jsonify(error="Document descriptions must be 500 characters or fewer."), 400
    if folder_id and connection.execute(
        "SELECT 1 FROM project_document_folders WHERE id = ? AND project_id = ?",
        (folder_id, project_id),
    ).fetchone() is None:
        return jsonify(error="Folder unavailable for this project."), 400
    if task_id and connection.execute(
        "SELECT 1 FROM project_tasks WHERE id = ? AND project_id = ?",
        (task_id, project_id),
    ).fetchone() is None:
        return jsonify(error="Task unavailable for this project."), 400
    if milestone_id:
        try:
            milestone_id = int(milestone_id)
        except (ValueError, TypeError):
            return jsonify(error="Choose a valid milestone."), 400
        if connection.execute(
            "SELECT 1 FROM project_milestones WHERE id = ? AND project_id = ?",
            (milestone_id, project_id),
        ).fetchone() is None:
            return jsonify(error="Milestone unavailable for this project."), 400
    document_id = uuid.uuid4().hex
    storage_key = uuid.uuid4().hex + suffix
    storage_dir = Path(app.config["PROJECT_DOCUMENT_DIR"]).resolve()
    storage_dir.mkdir(parents=True, exist_ok=True)
    destination = storage_dir / storage_key
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        used = connection.execute(
            "SELECT COALESCE(SUM(size_bytes), 0) FROM project_documents WHERE project_id = ?",
            (project_id,),
        ).fetchone()[0]
        if used + len(content) > MAX_PROJECT_STORAGE_SIZE:
            connection.rollback()
            return jsonify(error="This project has reached its 100 MB document storage limit."), 413
        with destination.open("xb") as document_file:
            document_file.write(content)
        connection.execute(
            """
            INSERT INTO project_documents (
                id, project_id, folder_id, task_id, milestone_id, original_name,
                storage_key, content_type, size_bytes, description, uploaded_by_user_id,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (document_id, project_id, folder_id, task_id, milestone_id, original_name,
             storage_key, PROJECT_DOCUMENT_TYPES[suffix], len(content), description, user["id"], now, now),
        )
        summary = user["full_name"] + " uploaded " + original_name
        record_project_activity(connection, project_id, user["id"], "document_uploaded", summary, "document", document_id)
        notify_project_members(connection, project, user, "document_uploaded", "document", document_id, summary)
        connection.commit()
    except (OSError, sqlite3.Error):
        connection.rollback()
        if destination.exists():
            destination.unlink()
        raise
    return jsonify(id=document_id, message="Document uploaded securely."), 201


@app.get("/api/projects/<project_id>/documents/<document_id>/download")
def download_project_document(project_id, document_id):
    _user, _project, error = require_project_context(project_id)
    if error:
        return error
    row = get_db().execute(
        """
        SELECT original_name, storage_key FROM project_documents
        WHERE id = ? AND project_id = ?
        """,
        (document_id, project_id),
    ).fetchone()
    if row is None:
        return jsonify(error="Document unavailable."), 404
    storage_dir = Path(app.config["PROJECT_DOCUMENT_DIR"]).resolve()
    return send_from_directory(
        storage_dir,
        row["storage_key"],
        as_attachment=True,
        download_name=row["original_name"],
    )


@app.patch("/api/projects/<project_id>/documents/<document_id>")
def update_project_document(project_id, document_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    connection = get_db()
    document = connection.execute(
        "SELECT * FROM project_documents WHERE id = ? AND project_id = ?",
        (document_id, project_id),
    ).fetchone()
    if document is None:
        return jsonify(error="Document unavailable."), 404
    name = secure_filename(str(data.get("name", document["original_name"])).strip())
    description = str(data.get("description", document["description"])).strip()
    folder_id = data.get("folderId", document["folder_id"]) or None
    if not name or Path(name).suffix.lower() != Path(document["original_name"]).suffix.lower():
        return jsonify(error="Keep the original file extension when renaming a document."), 400
    if len(description) > 500:
        return jsonify(error="Document descriptions must be 500 characters or fewer."), 400
    if folder_id and connection.execute(
        "SELECT 1 FROM project_document_folders WHERE id = ? AND project_id = ?",
        (folder_id, project_id),
    ).fetchone() is None:
        return jsonify(error="Folder unavailable for this project."), 400
    connection.execute(
        "UPDATE project_documents SET original_name = ?, description = ?, folder_id = ?, updated_at = ? WHERE id = ?",
        (name, description, folder_id, utc_text(), document_id),
    )
    record_project_activity(
        connection, project_id, user["id"], "document_updated",
        user["full_name"] + " updated a document.", "document", document_id,
    )
    connection.commit()
    return jsonify(message="Document details updated."), 200


@app.delete("/api/projects/<project_id>/documents/<document_id>")
def delete_project_document(project_id, document_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    connection = get_db()
    document = connection.execute(
        "SELECT storage_key, original_name, uploaded_by_user_id FROM project_documents WHERE id = ? AND project_id = ?",
        (document_id, project_id),
    ).fetchone()
    if document is None:
        return jsonify(error="Document unavailable."), 404
    if session.get("active_role") not in {"coordinator", "faculty"} and document["uploaded_by_user_id"] != user["id"]:
        return jsonify(error="Only the uploader or an authorised project lead can delete it."), 403
    connection.execute("BEGIN IMMEDIATE")
    connection.execute("DELETE FROM project_documents WHERE id = ?", (document_id,))
    record_project_activity(
        connection, project_id, user["id"], "document_deleted",
        user["full_name"] + " deleted a document.", "document", document_id,
    )
    connection.commit()
    file_path = Path(app.config["PROJECT_DOCUMENT_DIR"]).resolve() / document["storage_key"]
    if file_path.exists():
        file_path.unlink()
    return jsonify(message="Document deleted."), 200


@app.post("/api/projects/<project_id>/document-folders")
def create_project_document_folder(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    parent_id = data.get("parentId") or None
    if not 1 <= len(name) <= 80:
        return jsonify(error="Folder names must be 1–80 characters."), 400
    connection = get_db()
    if parent_id and connection.execute(
        "SELECT 1 FROM project_document_folders WHERE id = ? AND project_id = ?",
        (parent_id, project_id),
    ).fetchone() is None:
        return jsonify(error="Parent folder unavailable for this project."), 400
    folder_id = uuid.uuid4().hex
    connection.execute(
        """
        INSERT INTO project_document_folders (id, project_id, parent_folder_id, name, created_by_user_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (folder_id, project_id, parent_id, name, user["id"], utc_text()),
    )
    record_project_activity(
        connection, project_id, user["id"], "folder_created",
        user["full_name"] + " created folder " + name + ".", "folder", folder_id,
    )
    connection.commit()
    return jsonify(id=folder_id, message="Folder created."), 201


@app.post("/api/projects/<project_id>/research")
def create_project_research_entry(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    entry_type = str(data.get("type", "note")).strip()
    fields = {
        "title": str(data.get("title", "")).strip(),
        "content": str(data.get("content", "")).strip(),
        "url": str(data.get("url", "")).strip(),
        "authors": str(data.get("authors", "")).strip(),
        "year": str(data.get("year", "")).strip(),
        "publisher": str(data.get("publisher", "")).strip(),
        "doi": str(data.get("doi", "")).strip(),
    }
    if entry_type not in {"question", "finding", "note", "source", "interview", "survey", "fieldwork", "bibliography"}:
        return jsonify(error="Choose a valid research entry type."), 400
    if not 1 <= len(fields["title"]) <= 200 or len(fields["content"]) > 8000:
        return jsonify(error="Research titles must be 1–200 characters and notes up to 8,000."), 400
    if len(fields["url"]) > 1000 or len(fields["authors"]) > 500 or len(fields["publisher"]) > 300:
        return jsonify(error="Research reference fields are too long."), 400
    if fields["url"] and not fields["url"].startswith(("https://", "http://")):
        return jsonify(error="Source links must use http:// or https://."), 400
    entry_id = uuid.uuid4().hex
    now = utc_text()
    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO project_research_entries (
                id, project_id, entry_type, title, content, url, authors,
                publication_year, publisher, doi, created_by_user_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (entry_id, project_id, entry_type, fields["title"], fields["content"], fields["url"],
             fields["authors"], fields["year"], fields["publisher"], fields["doi"], user["id"], now, now),
        )
        meaningful = len(fields["content"]) >= 30 or bool(fields["url"] or fields["doi"])
        if meaningful and session.get("active_role") == "student":
            record_student_contribution(
                connection, user["id"], project_id, "research_activity",
                "Research: " + fields["title"], fields["content"] or fields["url"] or fields["doi"],
                "research", entry_id,
            )
            award_achievement(
                connection, user["id"], "curious_mind", "research", entry_id,
                "Contributed research to " + project["title"] + ".", project_id,
            )
            if entry_type in {"source", "bibliography"} and (fields["url"] or fields["doi"]):
                record_student_contribution(
                    connection, user["id"], project_id, "research_sharing",
                    "Shared a research source: " + fields["title"],
                    fields["url"] or ("DOI: " + fields["doi"]),
                    "research", entry_id,
                )
        summary = user["full_name"] + " added research: " + fields["title"]
        record_project_activity(connection, project_id, user["id"], "research_added", summary, "research", entry_id)
        notify_project_members(connection, project, user, "research_added", "research", entry_id, summary)
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(id=entry_id, message="Research entry saved."), 201


@app.post("/api/projects/<project_id>/ideas")
def create_project_brainstorm_idea(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    title = str(data.get("title", "")).strip()
    description = str(data.get("description", "")).strip()
    category = str(data.get("category", "Unsorted")).strip() or "Unsorted"
    if not 3 <= len(title) <= 160 or len(description) > 2000 or len(category) > 80:
        return jsonify(error="Use a 3–160 character title, description up to 2,000, and category up to 80."), 400
    idea_id = uuid.uuid4().hex
    now = utc_text()
    connection = get_db()
    connection.execute(
        """
        INSERT INTO project_brainstorm_ideas (
            id, project_id, created_by_user_id, title, description, category, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (idea_id, project_id, user["id"], title, description, category, now, now),
    )
    record_project_activity(
        connection, project_id, user["id"], "idea_created",
        user["full_name"] + " added an idea: " + title, "idea", idea_id,
    )
    connection.commit()
    return jsonify(id=idea_id, message="Idea added to the board."), 201


@app.patch("/api/projects/<project_id>/ideas/<idea_id>")
def update_project_brainstorm_idea(project_id, idea_id):
    user, _project, error = require_project_context(project_id, write=True)
    if error:
        return error
    connection = get_db()
    idea = connection.execute(
        "SELECT * FROM project_brainstorm_ideas WHERE id = ? AND project_id = ?",
        (idea_id, project_id),
    ).fetchone()
    if idea is None:
        return jsonify(error="Idea unavailable."), 404
    if session.get("active_role") not in {"coordinator", "faculty"} and idea["created_by_user_id"] != user["id"]:
        return jsonify(error="Only the idea creator or an authorised project lead can edit it."), 403
    data = request.get_json(silent=True) or {}
    title = str(data.get("title", idea["title"])).strip()
    description = str(data.get("description", idea["description"])).strip()
    category = str(data.get("category", idea["category"])).strip() or "Unsorted"
    promising = data.get("promising", bool(idea["is_promising"]))
    if not isinstance(promising, bool):
        return jsonify(error="Promising must be true or false."), 400
    if not 3 <= len(title) <= 160 or len(description) > 2000 or len(category) > 80:
        return jsonify(error="Use a 3–160 character title, description up to 2,000, and category up to 80."), 400
    connection.execute(
        """
        UPDATE project_brainstorm_ideas SET title = ?, description = ?, category = ?,
            is_promising = ?, updated_at = ? WHERE id = ?
        """,
        (title, description, category, int(promising), utc_text(), idea_id),
    )
    record_project_activity(
        connection, project_id, user["id"], "idea_updated",
        user["full_name"] + " updated a team idea.", "idea", idea_id,
    )
    connection.commit()
    return jsonify(message="Idea updated."), 200


@app.post("/api/projects/<project_id>/ideas/<idea_id>/vote")
def toggle_project_idea_vote(project_id, idea_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    connection = get_db()
    if connection.execute(
        "SELECT 1 FROM project_brainstorm_ideas WHERE id = ? AND project_id = ?",
        (idea_id, project_id),
    ).fetchone() is None:
        return jsonify(error="Idea unavailable."), 404
    vote = connection.execute(
        "SELECT 1 FROM project_brainstorm_votes WHERE idea_id = ? AND user_id = ?",
        (idea_id, user["id"]),
    ).fetchone()
    if vote:
        connection.execute(
            "DELETE FROM project_brainstorm_votes WHERE idea_id = ? AND user_id = ?",
            (idea_id, user["id"]),
        )
        voted = False
    else:
        connection.execute(
            "INSERT INTO project_brainstorm_votes (idea_id, user_id, created_at) VALUES (?, ?, ?)",
            (idea_id, user["id"], utc_text()),
        )
        voted = True
    record_project_activity(
        connection, project_id, user["id"], "idea_vote",
        user["full_name"] + (" voted for an idea." if voted else " removed an idea vote."),
        "idea", idea_id,
    )
    connection.commit()
    count = connection.execute(
        "SELECT COUNT(*) FROM project_brainstorm_votes WHERE idea_id = ?", (idea_id,)
    ).fetchone()[0]
    return jsonify(voted=voted, votes=count), 200


@app.post("/api/projects/<project_id>/ideas/<idea_id>/comments")
def comment_project_brainstorm_idea(project_id, idea_id):
    user, _project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    body = str(data.get("body", "")).strip()
    if not 1 <= len(body) <= 2000:
        return jsonify(error="Idea comments must be 1–2,000 characters."), 400
    connection = get_db()
    if connection.execute(
        "SELECT 1 FROM project_brainstorm_ideas WHERE id = ? AND project_id = ?",
        (idea_id, project_id),
    ).fetchone() is None:
        return jsonify(error="Idea unavailable."), 404
    parent_id = data.get("parentCommentId") or None
    if parent_id and connection.execute(
        """
        SELECT 1 FROM project_brainstorm_comments c
        JOIN project_brainstorm_ideas i ON i.id = c.idea_id
        WHERE c.id = ? AND c.idea_id = ? AND i.project_id = ?
        """,
        (parent_id, idea_id, project_id),
    ).fetchone() is None:
        return jsonify(error="Parent comment unavailable for this idea."), 400
    comment_id = uuid.uuid4().hex
    connection.execute(
        """
        INSERT INTO project_brainstorm_comments
        (id, idea_id, user_id, parent_comment_id, body, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (comment_id, idea_id, user["id"], parent_id, body, utc_text()),
    )
    record_project_activity(
        connection, project_id, user["id"], "idea_comment",
        user["full_name"] + " commented on a team idea.", "idea", idea_id,
    )
    connection.commit()
    return jsonify(id=comment_id, message="Comment added."), 201


@app.post("/api/projects/<project_id>/ideas/<idea_id>/convert-to-task")
def convert_project_idea_to_task(project_id, idea_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    connection = get_db()
    idea = connection.execute(
        "SELECT title, description, converted_task_id FROM project_brainstorm_ideas WHERE id = ? AND project_id = ?",
        (idea_id, project_id),
    ).fetchone()
    if idea is None:
        return jsonify(error="Idea unavailable."), 404
    if idea["converted_task_id"]:
        return jsonify(error="This idea already has a linked task.", taskId=idea["converted_task_id"]), 409
    task_id = uuid.uuid4().hex
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO project_tasks (
                id, project_id, title, description, status, priority, created_by_user_id,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'To Do', 'Normal', ?, ?, ?)
            """,
            (task_id, project_id, idea["title"], idea["description"], user["id"], now, now),
        )
        connection.execute(
            "UPDATE project_brainstorm_ideas SET converted_task_id = ?, updated_at = ? WHERE id = ?",
            (task_id, now, idea_id),
        )
        record_project_activity(
            connection, project_id, user["id"], "idea_converted",
            user["full_name"] + " converted an idea into a task.", "task", task_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(taskId=task_id, message="Idea converted into a task."), 201


def parse_amount_minor(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("Enter a valid monetary amount.")
    if not amount.is_finite() or amount <= 0 or amount > Decimal("999999999999.99"):
        raise ValueError("Amounts must be greater than zero and within the supported limit.")
    if amount != amount.quantize(Decimal("0.01")):
        raise ValueError("Amounts may have no more than two decimal places.")
    return int(amount * 100)


@app.put("/api/projects/<project_id>/budget")
def update_project_budget(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    currency = str(data.get("currency", "KES")).strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        return jsonify(error="Enter a three-letter currency code."), 400
    try:
        estimated_minor = 0 if str(data.get("estimatedAmount", "0")).strip() in {"", "0"} else parse_amount_minor(data["estimatedAmount"])
    except (KeyError, ValueError) as validation_error:
        return jsonify(error=str(validation_error)), 400
    connection = get_db()
    connection.execute(
        """
        INSERT INTO project_budget_settings (
            project_id, currency, estimated_amount_minor, updated_by_user_id, updated_at
        ) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(project_id) DO UPDATE SET currency = excluded.currency,
            estimated_amount_minor = excluded.estimated_amount_minor,
            updated_by_user_id = excluded.updated_by_user_id, updated_at = excluded.updated_at
        """,
        (project_id, currency, estimated_minor, user["id"], utc_text()),
    )
    record_project_activity(
        connection, project_id, user["id"], "budget_updated",
        user["full_name"] + " updated the project budget.", "budget", project_id,
    )
    connection.commit()
    return jsonify(message="Budget settings saved."), 200


@app.post("/api/projects/<project_id>/budget/expenses")
def create_project_expense(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    category = str(data.get("category", "")).strip()
    description = str(data.get("description", "")).strip()
    expense_date = str(data.get("date", date.today().isoformat())).strip()
    funding_source = str(data.get("fundingSource", "")).strip()
    try:
        amount_minor = parse_amount_minor(data.get("amount"))
        date.fromisoformat(expense_date)
        contributor_value = data.get("contributorUserId")
        if contributor_value:
            contributor_id = valid_project_assignee(get_db(), project, contributor_value)
        else:
            contributor_id = user["id"] if project_user_is_member(get_db(), project, user["id"]) else None
    except ValueError as validation_error:
        return jsonify(error=str(validation_error) if str(validation_error) else "Enter a valid expense date."), 400
    if not 1 <= len(category) <= 80 or not 1 <= len(description) <= 500 or len(funding_source) > 160:
        return jsonify(error="Add a category and description; keep them within the displayed limits."), 400
    settings = get_db().execute(
        "SELECT currency FROM project_budget_settings WHERE project_id = ?", (project_id,)
    ).fetchone()
    currency = settings["currency"] if settings else "KES"
    entry_id = uuid.uuid4().hex
    connection = get_db()
    connection.execute(
        """
        INSERT INTO project_budget_entries (
            id, project_id, entry_type, category, description, amount_minor, currency,
            funding_source, contributor_user_id, created_by_user_id, expense_date, created_at
        ) VALUES (?, ?, 'expense', ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (entry_id, project_id, category, description, amount_minor, currency, funding_source,
         contributor_id, user["id"], expense_date, utc_text()),
    )
    record_project_activity(
        connection, project_id, user["id"], "expense_recorded",
        user["full_name"] + " recorded a project expense.", "budget_entry", entry_id,
    )
    notify_project_members(
        connection, project, user, "expense_recorded", "budget_entry", entry_id,
        user["full_name"] + " recorded a project expense.",
    )
    connection.commit()
    return jsonify(id=entry_id, message="Expense recorded."), 201


@app.post("/api/projects/<project_id>/meetings")
def create_project_meeting(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    title = str(data.get("title", "")).strip()
    agenda = str(data.get("agenda", "")).strip()
    scheduled_at = str(data.get("scheduledAt", "")).strip()
    attendees = data.get("attendeeIds", [])
    if not isinstance(attendees, list) or not 1 <= len(title) <= 160 or len(agenda) > 3000:
        return jsonify(error="Add a meeting title, agenda under 3,000 characters, and attendee list."), 400
    try:
        datetime.fromisoformat(scheduled_at.replace("Z", "+00:00"))
        attendee_ids = sorted({int(item) for item in attendees})
    except (TypeError, ValueError):
        return jsonify(error="Enter a valid meeting date and teammate list."), 400
    if any(not project_user_is_member(get_db(), project, item) for item in attendee_ids):
        return jsonify(error="Meeting attendees must be project teammates."), 400
    meeting_id = uuid.uuid4().hex
    now = utc_text()
    connection = get_db()
    connection.execute(
        """
        INSERT INTO project_meetings (
            id, project_id, title, agenda, scheduled_at, attendee_ids_json,
            organizer_user_id, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (meeting_id, project_id, title, agenda, scheduled_at, json.dumps(attendee_ids), user["id"], now, now),
    )
    record_project_activity(
        connection, project_id, user["id"], "meeting_scheduled",
        user["full_name"] + " scheduled a project meeting: " + title, "meeting", meeting_id,
    )
    notify_project_members(
        connection, project, user, "meeting_scheduled", "meeting", meeting_id,
        user["full_name"] + " scheduled a project meeting: " + title,
    )
    connection.commit()
    return jsonify(id=meeting_id, message="Meeting scheduled."), 201


@app.patch("/api/projects/<project_id>/meetings/<meeting_id>")
def update_project_meeting(project_id, meeting_id):
    user, _project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    minutes = str(data.get("minutes", "")).strip()
    decisions = str(data.get("decisions", "")).strip()
    action_ids = data.get("actionTaskIds", [])
    if len(minutes) > 8000 or len(decisions) > 4000 or not isinstance(action_ids, list):
        return jsonify(error="Minutes, decisions, or follow-up actions are invalid."), 400
    connection = get_db()
    meeting = connection.execute(
        "SELECT 1 FROM project_meetings WHERE id = ? AND project_id = ?",
        (meeting_id, project_id),
    ).fetchone()
    if meeting is None:
        return jsonify(error="Meeting unavailable."), 404
    action_ids = list(dict.fromkeys(str(task_id) for task_id in action_ids))
    for task_id in action_ids:
        if connection.execute(
            "SELECT 1 FROM project_tasks WHERE id = ? AND project_id = ?",
            (task_id, project_id),
        ).fetchone() is None:
            return jsonify(error="Follow-up tasks must belong to this project."), 400
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE project_meetings SET minutes = ?, decisions = ?, updated_at = ? WHERE id = ?",
            (minutes, decisions, utc_text(), meeting_id),
        )
        connection.execute("DELETE FROM project_meeting_actions WHERE meeting_id = ?", (meeting_id,))
        connection.executemany(
            "INSERT INTO project_meeting_actions (meeting_id, task_id) VALUES (?, ?)",
            [(meeting_id, task_id) for task_id in action_ids],
        )
        record_project_activity(
            connection, project_id, user["id"], "meeting_updated",
            user["full_name"] + " updated meeting notes and follow-ups.", "meeting", meeting_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Meeting notes saved."), 200


@app.post("/api/projects/<project_id>/milestones/<int:milestone_id>/evidence")
def submit_milestone_evidence(project_id, milestone_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    evidence_text = str(data.get("evidence", "")).strip()
    document_id = data.get("documentId") or None
    if not 10 <= len(evidence_text) <= 5000:
        return jsonify(error="Add milestone evidence between 10 and 5,000 characters."), 400
    connection = get_db()
    milestone = connection.execute(
        "SELECT status, review_status FROM project_milestones WHERE id = ? AND project_id = ?",
        (milestone_id, project_id),
    ).fetchone()
    if milestone is None:
        return jsonify(error="Milestone unavailable."), 404
    if milestone["status"] != "Completed":
        return jsonify(error="Complete the milestone before submitting evidence."), 409
    if document_id and connection.execute(
        "SELECT 1 FROM project_documents WHERE id = ? AND project_id = ?",
        (document_id, project_id),
    ).fetchone() is None:
        return jsonify(error="Evidence documents must belong to this project."), 400
    latest = connection.execute(
        """
        SELECT revision, status FROM project_milestone_evidence
        WHERE milestone_id = ? ORDER BY revision DESC LIMIT 1
        """,
        (milestone_id,),
    ).fetchone()
    if latest and latest["status"] == "Pending":
        return jsonify(error="Evidence is already awaiting faculty review."), 409
    revision = latest["revision"] + 1 if latest else 1
    evidence_id = uuid.uuid4().hex
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO project_milestone_evidence (
                id, project_id, milestone_id, document_id, revision, evidence,
                status, submitted_by_user_id, submitted_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?, ?)
            """,
            (evidence_id, project_id, milestone_id, document_id, revision, evidence_text, user["id"], now),
        )
        connection.execute(
            """
            UPDATE project_milestones SET review_status = 'Pending',
                review_requested_at = ?, review_note = NULL
            WHERE id = ? AND project_id = ?
            """,
            (now, milestone_id, project_id),
        )
        summary = user["full_name"] + " submitted milestone evidence (revision " + str(revision) + ")."
        record_project_activity(
            connection, project_id, user["id"], "milestone_evidence_submitted",
            summary, "milestone_evidence", evidence_id,
        )
        notify_project_members(
            connection, project, user, "milestone_evidence_submitted",
            "milestone_evidence", evidence_id, summary,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(id=evidence_id, revision=revision, message="Evidence submitted for optional faculty review."), 201


@app.post("/api/faculty/projects/<project_id>/milestone-evidence/<evidence_id>/decision")
def decide_milestone_evidence(project_id, evidence_id):
    faculty, project, error = require_assigned_faculty_project(project_id)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", "")).strip()
    feedback = str(data.get("feedback", "")).strip()
    if decision not in {"Approved", "Request changes"}:
        return jsonify(error="Choose Approve or Request changes."), 400
    if decision == "Request changes" and not 3 <= len(feedback) <= 2000:
        return jsonify(error="Add revision guidance between 3 and 2,000 characters."), 400
    connection = get_db()
    evidence = connection.execute(
        """
        SELECT e.milestone_id, e.status, e.revision, e.submitted_by_user_id,
            p.members_json, p.id,
            (SELECT MAX(latest.revision) FROM project_milestone_evidence latest
             WHERE latest.milestone_id = e.milestone_id) AS latest_revision
        FROM project_milestone_evidence e JOIN projects p ON p.id = e.project_id
        WHERE e.id = ? AND e.project_id = ?
        """,
        (evidence_id, project_id),
    ).fetchone()
    if evidence is None:
        return jsonify(error="Milestone evidence unavailable."), 404
    if evidence["revision"] != evidence["latest_revision"]:
        return jsonify(error="Only the latest milestone evidence revision can be reviewed."), 409
    if evidence["status"] != "Pending":
        return jsonify(error="This evidence has already been reviewed."), 409
    try:
        connection.execute("BEGIN IMMEDIATE")
        reviewed_at = utc_text()
        connection.execute(
            """
            UPDATE project_milestone_evidence SET status = ?, feedback = ?,
                reviewed_by_user_id = ?, reviewed_at = ? WHERE id = ?
            """,
            (decision if decision == "Approved" else "Changes requested",
             feedback, faculty["id"], reviewed_at, evidence_id),
        )
        connection.execute(
            """
            UPDATE project_milestones SET review_status = ?, review_note = ?,
                reviewed_at = ?, reviewed_by_user_id = ?
            WHERE id = ? AND project_id = ?
            """,
            (decision if decision == "Approved" else "Changes requested", feedback or None,
             reviewed_at, faculty["id"], evidence["milestone_id"], project_id),
        )
        summary = "Faculty " + ("approved" if decision == "Approved" else "requested changes to") + " milestone evidence."
        record_project_activity(
            connection, project_id, faculty["id"], "milestone_evidence_reviewed",
            summary, "milestone_evidence", evidence_id,
        )
        if decision == "Approved":
            record_student_contribution(
                connection, evidence["submitted_by_user_id"], project_id,
                "milestone_evidence", "Faculty-approved milestone evidence",
                "Evidence revision " + str(evidence["revision"]) + " was approved.",
                "milestone_evidence", evidence_id,
                scope="Individual", verification_status="Verified",
                verified_by_user_id=faculty["id"],
            )
            award_achievement(
                connection, evidence["submitted_by_user_id"], "project_builder",
                "milestone_evidence", evidence_id,
                "Faculty approved a milestone for " + project["title"] + ".", project_id,
            )
        notify_project_members(
            connection, get_project_row(connection, project_id), faculty,
            "milestone_evidence_reviewed", "milestone_evidence", evidence_id, summary,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Milestone feedback saved.", status=decision), 200


def snapshot_project_deliverable(connection, deliverable_id, project_id):
    row = connection.execute(
        "SELECT * FROM project_deliverables WHERE id = ? AND project_id = ?",
        (deliverable_id, project_id),
    ).fetchone()
    if row is None:
        return
    revision = connection.execute(
        """
        SELECT COALESCE(MAX(revision), 0) + 1
        FROM project_deliverable_history WHERE deliverable_id = ?
        """,
        (deliverable_id,),
    ).fetchone()[0]
    connection.execute(
        """
        INSERT INTO project_deliverable_history (
            deliverable_id, project_id, revision, document_id, deliverable_type,
            title, description, is_final, status, feedback, submitted_by_user_id,
            submitted_at, reviewed_by_user_id, reviewed_at, recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            row["id"], project_id, revision, row["document_id"],
            row["deliverable_type"], row["title"], row["description"],
            row["is_final"], row["status"], row["feedback"],
            row["submitted_by_user_id"], row["submitted_at"],
            row["reviewed_by_user_id"], row["reviewed_at"], utc_text(),
        ),
    )


@app.post("/api/projects/<project_id>/deliverables")
def submit_project_deliverable(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    deliverable_type = str(data.get("type", "")).strip()
    title = str(data.get("title", "")).strip()
    description = str(data.get("description", "")).strip()
    document_id = data.get("documentId") or None
    is_final = bool(data.get("final", False))
    allowed_types = {
        "Research report", "Presentation", "Prototype", "Software project", "Policy brief",
        "Community report", "Business proposal", "Design", "Other",
    }
    if deliverable_type not in allowed_types:
        return jsonify(error="Choose a valid deliverable type."), 400
    if not 3 <= len(title) <= 200 or not 10 <= len(description) <= 5000:
        return jsonify(error="Add a title (3–200 characters) and description (10–5,000 characters)."), 400
    connection = get_db()
    if document_id and connection.execute(
        "SELECT 1 FROM project_documents WHERE id = ? AND project_id = ?",
        (document_id, project_id),
    ).fetchone() is None:
        return jsonify(error="Deliverable documents must belong to this project."), 400
    deliverable_id = uuid.uuid4().hex
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO project_deliverables (
                id, project_id, document_id, deliverable_type, title, description,
                is_final, submitted_by_user_id, submitted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (deliverable_id, project_id, document_id, deliverable_type, title,
             description, int(is_final), user["id"], now),
        )
        snapshot_project_deliverable(connection, deliverable_id, project_id)
        summary = user["full_name"] + " submitted a deliverable: " + title
        record_project_activity(
            connection, project_id, user["id"], "deliverable_submitted",
            summary, "deliverable", deliverable_id,
        )
        notify_project_members(
            connection, project, user, "deliverable_submitted",
            "deliverable", deliverable_id, summary,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(id=deliverable_id, message="Deliverable submitted for faculty review."), 201


@app.patch("/api/projects/<project_id>/deliverables/<deliverable_id>")
def resubmit_project_deliverable(project_id, deliverable_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    title = str(data.get("title", "")).strip()
    description = str(data.get("description", "")).strip()
    document_id = data.get("documentId") or None
    if not 3 <= len(title) <= 200 or not 10 <= len(description) <= 5000:
        return jsonify(error="Add a title (3–200 characters) and description (10–5,000 characters)."), 400
    connection = get_db()
    deliverable = connection.execute(
        "SELECT status, deliverable_type FROM project_deliverables WHERE id = ? AND project_id = ?",
        (deliverable_id, project_id),
    ).fetchone()
    if deliverable is None:
        return jsonify(error="Deliverable unavailable."), 404
    if deliverable["status"] != "Changes requested":
        return jsonify(error="Only deliverables returned for revision can be resubmitted."), 409
    if document_id and connection.execute(
        "SELECT 1 FROM project_documents WHERE id = ? AND project_id = ?",
        (document_id, project_id),
    ).fetchone() is None:
        return jsonify(error="Deliverable documents must belong to this project."), 400
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            UPDATE project_deliverables SET title = ?, description = ?, document_id = ?,
                status = 'Submitted', feedback = '', submitted_by_user_id = ?,
                submitted_at = ?, reviewed_by_user_id = NULL, reviewed_at = NULL,
                portfolio_shareable = 0
            WHERE id = ? AND project_id = ?
            """,
            (title, description, document_id, user["id"], utc_text(), deliverable_id, project_id),
        )
        snapshot_project_deliverable(connection, deliverable_id, project_id)
        summary = user["full_name"] + " resubmitted a revised deliverable: " + title
        record_project_activity(
            connection, project_id, user["id"], "deliverable_resubmitted",
            summary, "deliverable", deliverable_id,
        )
        notify_project_members(
            connection, project, user, "deliverable_resubmitted",
            "deliverable", deliverable_id, summary,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Revised deliverable resubmitted for faculty review."), 200


@app.post("/api/faculty/projects/<project_id>/deliverables/<deliverable_id>/decision")
def decide_project_deliverable(project_id, deliverable_id):
    faculty, project, error = require_assigned_faculty_project(project_id)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", "")).strip()
    feedback = str(data.get("feedback", "")).strip()
    if decision not in {"Approved", "Request changes"}:
        return jsonify(error="Choose Approve or Request changes."), 400
    if decision == "Request changes" and not 3 <= len(feedback) <= 2000:
        return jsonify(error="Add feedback between 3 and 2,000 characters."), 400
    portfolio_shareable = data.get("portfolioShareable", False)
    if not isinstance(portfolio_shareable, bool):
        return jsonify(error="Choose whether the approved deliverable may be shared in student portfolios."), 400
    connection = get_db()
    deliverable = connection.execute(
        """
        SELECT status, submitted_by_user_id, deliverable_type, is_final
        FROM project_deliverables WHERE id = ? AND project_id = ?
        """,
        (deliverable_id, project_id),
    ).fetchone()
    if deliverable is None:
        return jsonify(error="Deliverable unavailable."), 404
    if deliverable["status"] != "Submitted":
        return jsonify(error="This deliverable has already been reviewed."), 409
    if portfolio_shareable and (decision != "Approved" or not deliverable["is_final"]):
        return jsonify(error="Only a faculty-approved final deliverable can be released to portfolios."), 400
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            UPDATE project_deliverables SET status = ?, feedback = ?,
                reviewed_by_user_id = ?, reviewed_at = ?, portfolio_shareable = ? WHERE id = ?
            """,
            (decision if decision == "Approved" else "Changes requested",
             feedback, faculty["id"], utc_text(), int(portfolio_shareable), deliverable_id),
        )
        snapshot_project_deliverable(connection, deliverable_id, project_id)
        summary = "Faculty " + ("approved" if decision == "Approved" else "requested changes to") + " a deliverable."
        record_project_activity(
            connection, project_id, faculty["id"], "deliverable_reviewed",
            summary, "deliverable", deliverable_id,
        )
        if decision == "Approved" and deliverable["submitted_by_user_id"] is not None:
            record_student_contribution(
                connection, deliverable["submitted_by_user_id"], project_id,
                "deliverable", "Faculty-approved deliverable",
                "Faculty approved " + deliverable["deliverable_type"] + ".",
                "deliverable", deliverable_id,
                verification_status="Verified", verified_by_user_id=faculty["id"],
            )
            if deliverable["is_final"] and deliverable["deliverable_type"].casefold() == "research report":
                award_achievement(
                    connection, deliverable["submitted_by_user_id"], "research_excellence",
                    "deliverable", deliverable_id,
                    "Faculty approved the final research report for " + project["title"] + ".",
                    project_id,
                )
        notify_project_members(
            connection, get_project_row(connection, project_id), faculty,
            "deliverable_reviewed", "deliverable", deliverable_id, summary,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Deliverable review saved.", status=decision), 200


@app.patch("/api/projects/<project_id>/configuration")
def update_project_configuration(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    if session.get("active_role") not in {"coordinator", "faculty"}:
        return jsonify(error="Only coordinators or faculty may edit project configuration."), 403
    data = request.get_json(silent=True) or {}
    template_key = str(data.get("templateKey", project["template_key"])).strip()
    start_date = str(data.get("startDate", project["start_date"]) or "").strip() or None
    end_date = str(data.get("endDate", project["end_date"]) or "").strip() or None
    if get_db().execute("SELECT 1 FROM project_templates WHERE id = ?", (template_key,)).fetchone() is None:
        return jsonify(error="Choose an available project template."), 400
    try:
        if start_date:
            date.fromisoformat(start_date)
        if end_date:
            date.fromisoformat(end_date)
    except ValueError:
        return jsonify(error="Enter valid project start and end dates."), 400
    if start_date and end_date and end_date < start_date:
        return jsonify(error="The project end date must be on or after the start date."), 400
    connection = get_db()
    connection.execute(
        "UPDATE projects SET template_key = ?, start_date = ?, end_date = ? WHERE id = ?",
        (template_key, start_date, end_date, project_id),
    )
    record_project_activity(
        connection, project_id, user["id"], "project_configuration",
        user["full_name"] + " updated the project plan.", "project", project_id,
    )
    connection.commit()
    return jsonify(message="Project configuration updated."), 200


@app.get("/api/project-templates")
def list_project_templates():
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    if session.get("active_role") not in {"coordinator", "faculty"}:
        return jsonify(error="Only coordinators or faculty may manage project templates."), 403
    templates = [
        {
            "id": row["id"], "name": row["name"], "projectType": row["project_type"],
            "milestones": json.loads(row["milestones_json"]),
            "tools": json.loads(row["tools_json"]),
            "deliverables": json.loads(row["deliverables_json"]),
        }
        for row in get_db().execute("SELECT * FROM project_templates ORDER BY name")
    ]
    return jsonify(templates=templates)


@app.put("/api/project-templates/<template_id>")
def update_project_template(template_id):
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    if session.get("active_role") not in {"coordinator", "faculty"}:
        return jsonify(error="Only coordinators or faculty may edit project templates."), 403
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    project_type = str(data.get("projectType", "")).strip()
    lists = {}
    for key in ("milestones", "tools", "deliverables"):
        value = data.get(key)
        if not isinstance(value, list) or len(value) > 20:
            return jsonify(error="Template milestone, tool, and deliverable fields must be lists of up to 20 items."), 400
        normalized = [str(item).strip() for item in value]
        if any(not item or len(item) > 160 for item in normalized):
            return jsonify(error="Template items must be 1–160 characters."), 400
        lists[key] = normalized
    if not 2 <= len(name) <= 100 or not 2 <= len(project_type) <= 100:
        return jsonify(error="Template name and project type must be 2–100 characters."), 400
    connection = get_db()
    cursor = connection.execute(
        """
        UPDATE project_templates SET name = ?, project_type = ?, milestones_json = ?,
            tools_json = ?, deliverables_json = ?, updated_by_user_id = ?, updated_at = ?
        WHERE id = ?
        """,
        (name, project_type, json.dumps(lists["milestones"]), json.dumps(lists["tools"]),
         json.dumps(lists["deliverables"]), user["id"], utc_text(), template_id),
    )
    if cursor.rowcount == 0:
        connection.rollback()
        return jsonify(error="Template unavailable."), 404
    connection.commit()
    return jsonify(message="Project template saved."), 200


@app.post("/api/projects/<project_id>/apply-template")
def apply_project_template(project_id):
    user, project, error = require_project_context(project_id, write=True)
    if error:
        return error
    if session.get("active_role") not in {"coordinator", "faculty"}:
        return jsonify(error="Only coordinators or faculty may apply project templates."), 403
    template = get_db().execute(
        "SELECT * FROM project_templates WHERE id = ?", (project["template_key"],)
    ).fetchone()
    if template is None:
        return jsonify(error="Project template unavailable."), 404
    connection = get_db()
    existing = connection.execute(
        "SELECT status, review_status FROM project_milestones WHERE project_id = ?",
        (project_id,),
    ).fetchall()
    if any(row["status"] != "Not started" or row["review_status"] != "None" for row in existing):
        return jsonify(error="A template can only be applied before milestone progress or reviews begin."), 409
    if connection.execute(
        "SELECT 1 FROM project_milestone_evidence WHERE project_id = ? LIMIT 1",
        (project_id,),
    ).fetchone():
        return jsonify(error="A template cannot replace milestones that already have evidence."), 409
    titles = json.loads(template["milestones_json"])
    if not titles:
        return jsonify(error="This template needs at least one milestone."), 400
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM project_milestones WHERE project_id = ?", (project_id,))
        connection.executemany(
            """
            INSERT INTO project_milestones (project_id, title, position, status)
            VALUES (?, ?, ?, 'Not started')
            """,
            [(project_id, title, index) for index, title in enumerate(titles, 1)],
        )
        record_project_activity(
            connection, project_id, user["id"], "template_applied",
            user["full_name"] + " applied the " + template["name"] + " workflow.",
            "template", template["id"],
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Template milestones applied."), 200


@app.get("/api/projects/<project_id>/workspace")
def project_workspace(project_id):
    user, error = require_student()
    if error:
        return error
    connection = get_db()
    project = connection.execute(
        "SELECT * FROM projects WHERE id = ?",
        (project_id,),
    ).fetchone()
    if project is None:
        return jsonify(error="Project unavailable."), 404
    if not project_user_is_member(connection, project, user["id"]):
        return jsonify(error="Project access requires approved membership."), 403
    workspace = project_from_row(project)
    workspace["members"] = [
        {"name": member["name"], "focus": member["focus"]}
        for member in workspace["members"]
    ]
    milestone_rows = connection.execute(
        """
        SELECT id, title, position, status, review_status, review_note,
            review_requested_at, reviewed_at
        FROM project_milestones WHERE project_id = ? ORDER BY position
        """,
        (project_id,),
    ).fetchall()
    workspace["milestones"] = [
        {
            "id": row["id"],
            "title": row["title"],
            "position": row["position"],
            "status": row["status"],
            "reviewStatus": row["review_status"],
            "reviewNote": row["review_note"],
            "reviewRequestedAt": row["review_requested_at"],
            "reviewedAt": row["reviewed_at"],
        }
        for row in milestone_rows
    ]
    task_rows = connection.execute(
        "SELECT status FROM project_tasks WHERE project_id = ?",
        (project_id,),
    ).fetchall()
    completed_work = sum(row["status"] == "Completed" for row in milestone_rows)
    completed_work += sum(row["status"] == "Completed" for row in task_rows)
    total_work = len(milestone_rows) + len(task_rows)
    workspace["progress"] = round(100 * completed_work / total_work) if total_work else 0
    return jsonify(project=workspace), 200


@app.post("/api/projects/<project_id>/milestones/<int:milestone_id>/status")
def update_project_milestone(project_id, milestone_id):
    user, error = require_student()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    status = str(data.get("status", "")).strip()
    if status not in {"In progress", "Completed"}:
        return jsonify(error="Choose In progress or Completed."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        project = connection.execute(
            "SELECT * FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        if project is None or not project_user_is_member(connection, project, user["id"]):
            connection.rollback()
            return jsonify(error="Project access requires approved membership."), 403
        if (project is None or project["project_status"] != "Active"
                or project["submission_status"] != "Published"):
            connection.rollback()
            return jsonify(error="This project is not accepting progress updates."), 409
        milestone = connection.execute(
            """
            SELECT status FROM project_milestones WHERE id = ? AND project_id = ?
            """,
            (milestone_id, project_id),
        ).fetchone()
        if milestone is None:
            connection.rollback()
            return jsonify(error="Milestone unavailable."), 404
        if status == "Completed" and milestone["status"] != "In progress":
            connection.rollback()
            return jsonify(error="Start this milestone before marking it complete."), 409
        if status == "In progress":
            connection.execute(
                """
                UPDATE project_milestones SET status = 'In progress',
                    review_status = 'None', review_note = NULL,
                    review_requested_at = NULL, reviewed_at = NULL,
                    reviewed_by_user_id = NULL
                WHERE id = ? AND project_id = ?
                """,
                (milestone_id, project_id),
            )
        else:
            connection.execute(
                "UPDATE project_milestones SET status = 'Completed' WHERE id = ? AND project_id = ?",
                (milestone_id, project_id),
            )
        record_project_activity(
            connection,
            project_id,
            user["id"],
            "milestone_progress",
            user["full_name"] + " updated milestone progress.",
            "milestone",
            str(milestone_id),
        )
        notify_project_members(
            connection,
            project,
            user,
            "milestone_progress",
            "milestone",
            str(milestone_id),
            user["full_name"] + " updated milestone progress.",
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Milestone progress updated."), 200


@app.post("/api/projects/<project_id>/milestones/<int:milestone_id>/review")
def request_milestone_review(project_id, milestone_id):
    user, error = require_student()
    if error:
        return error

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        project = connection.execute(
            "SELECT * FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        if project is None or not project_user_is_member(connection, project, user["id"]):
            connection.rollback()
            return jsonify(error="Project access requires approved membership."), 403
        if (project is None or project["project_status"] != "Active"
                or project["submission_status"] != "Published"):
            connection.rollback()
            return jsonify(error="This project is not accepting review requests."), 409
        milestone = connection.execute(
            """
            SELECT status, review_status FROM project_milestones
            WHERE id = ? AND project_id = ?
            """,
            (milestone_id, project_id),
        ).fetchone()
        if milestone is None:
            connection.rollback()
            return jsonify(error="Milestone unavailable."), 404
        if milestone["status"] != "Completed":
            connection.rollback()
            return jsonify(error="Complete this milestone before requesting a review."), 409
        if milestone["review_status"] != "None":
            connection.rollback()
            return jsonify(error="This milestone already has a review request or decision."), 409
        connection.execute(
            """
            UPDATE project_milestones SET review_status = 'Pending',
                review_requested_at = ?, review_note = NULL
            WHERE id = ? AND project_id = ?
            """,
            (utc_text(), milestone_id, project_id),
        )
        record_project_activity(
            connection,
            project_id,
            user["id"],
            "milestone_review_requested",
            user["full_name"] + " requested a milestone review.",
            "milestone",
            str(milestone_id),
        )
        notify_project_members(
            connection,
            project,
            user,
            "milestone_review_requested",
            "milestone",
            str(milestone_id),
            user["full_name"] + " requested a milestone review.",
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Review request sent. Your team can continue working."), 200


@app.post("/api/projects/<project_id>/completion-request")
def request_project_completion(project_id):
    user, error = require_student()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    note = str(data.get("note", "")).strip()
    if not 20 <= len(note) <= 2000:
        return jsonify(error="Describe the outcome in 20–2,000 characters."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        project = connection.execute(
            "SELECT * FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        if project is None or not project_user_is_member(connection, project, user["id"]):
            connection.rollback()
            return jsonify(error="Only accepted team members can submit an outcome."), 403
        if project["submission_status"] != "Published" or project["project_status"] != "Active":
            connection.rollback()
            return jsonify(error="This project is not accepting an outcome yet."), 409
        requested_at = utc_text()
        connection.execute(
            """
            UPDATE projects SET project_status = 'Review requested',
                completion_requested_at = ?, completion_note = ?, faculty_feedback = NULL
            WHERE id = ?
            """,
            (requested_at, note, project_id),
        )
        summary = user["full_name"] + " submitted the project outcome for faculty review."
        record_project_activity(
            connection, project_id, user["id"], "project_outcome_submitted",
            summary, "project", project_id,
        )
        notify_project_members(
            connection, project, user, "project_outcome_submitted",
            "project", project_id, summary,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Outcome sent to the faculty supervisor."), 200


@app.get("/api/faculty/dashboard")
def faculty_dashboard():
    faculty, error = require_faculty()
    if error:
        return error
    connection = get_db()
    filters = []
    parameters = [faculty["id"]]
    project_filter = request.args.get("project", "").strip()
    status_filter = request.args.get("status", "").strip()
    discipline_filter = request.args.get("discipline", "").strip()
    date_from = request.args.get("from", "").strip()
    date_to = request.args.get("to", "").strip()
    allowed_statuses = {
        "Active", "Review requested", "Awaiting partner", "Completed",
        "Terminated", "Rejected",
    }
    if status_filter and status_filter not in allowed_statuses:
        return jsonify(error="Choose a valid project status filter."), 400
    for field_name, value in (("from", date_from), ("to", date_to)):
        if value:
            try:
                parsed = date.fromisoformat(value)
            except ValueError:
                return jsonify(error="Use YYYY-MM-DD for date filters."), 400
            if parsed.isoformat() != value:
                return jsonify(error="Use YYYY-MM-DD for date filters."), 400
            if field_name == "from":
                filters.append("date(COALESCE(p.end_date, p.created_at)) >= date(?)")
            else:
                filters.append("date(COALESCE(p.end_date, p.created_at)) <= date(?)")
            parameters.append(value)
    if project_filter:
        filters.append("(p.id = ? OR p.title LIKE ?)")
        parameters.extend((project_filter, "%" + project_filter + "%"))
    if status_filter:
        filters.append("p.project_status = ?")
        parameters.append(status_filter)
    if discipline_filter:
        filters.append("p.discipline = ?")
        parameters.append(discipline_filter)
    where_clause = " AND ".join(
        ["p.submission_status = 'Published'", "s.faculty_user_id = ?", "s.removed_at IS NULL"]
        + filters
    )
    project_rows = connection.execute(
        f"""
        SELECT p.*, partner.full_name AS partner_name, coordinator.full_name AS coordinator_name,
            (SELECT COUNT(*) FROM applications a WHERE a.project_id = p.id) AS application_count,
            (SELECT COUNT(*) FROM applications a WHERE a.project_id = p.id AND a.status = 'Pending') AS pending_count,
            (SELECT COUNT(*) FROM applications a WHERE a.project_id = p.id AND a.status = 'Approved') AS accepted_count,
            (SELECT COUNT(*) FROM applications a WHERE a.project_id = p.id AND a.status = 'Not selected') AS declined_count,
            (SELECT reviewer.full_name FROM applications a
                JOIN users reviewer ON reviewer.id = a.reviewed_by_user_id
                WHERE a.project_id = p.id ORDER BY a.updated_at DESC LIMIT 1) AS last_coordinator,
            (SELECT a.updated_at FROM applications a
                WHERE a.project_id = p.id AND a.reviewed_by_user_id IS NOT NULL
                ORDER BY a.updated_at DESC LIMIT 1) AS last_coordinator_action_at,
            (SELECT COUNT(*) FROM project_milestone_evidence e
                WHERE e.project_id = p.id AND e.status = 'Pending') AS pending_milestone_reviews,
            (SELECT COUNT(*) FROM project_deliverables d
                WHERE d.project_id = p.id AND d.status = 'Submitted') AS pending_deliverable_reviews,
            (SELECT COUNT(*) FROM student_contributions c
                WHERE c.project_id = p.id AND c.verification_status = 'Pending')
                AS pending_contribution_reviews
        FROM projects p
        JOIN project_supervisors s ON s.project_id = p.id
        LEFT JOIN users partner ON partner.id = p.owner_user_id
        LEFT JOIN users coordinator ON coordinator.id = p.coordinator_user_id
        WHERE {where_clause}
        ORDER BY CASE p.project_status
            WHEN 'Review requested' THEN 0 WHEN 'Active' THEN 1 ELSE 2 END, p.created_at DESC
        """,
        parameters,
    ).fetchall()

    projects = []
    for row in project_rows:
        project = project_from_row(row)
        project["partnerName"] = row["partner_name"]
        project["coordinatorName"] = row["coordinator_name"]
        project["applicationStats"] = {
            "total": row["application_count"],
            "pending": row["pending_count"],
            "accepted": row["accepted_count"],
            "declined": row["declined_count"],
        }
        project["lastCoordinator"] = row["last_coordinator"]
        project["lastCoordinatorActionAt"] = row["last_coordinator_action_at"]
        project["pendingMilestoneReviews"] = row["pending_milestone_reviews"]
        project["pendingDeliverableReviews"] = row["pending_deliverable_reviews"]
        project["pendingContributionReviews"] = row["pending_contribution_reviews"]
        project["upcomingDeadline"] = min(
            [
                deadline
                for deadline in (row["end_date"], row["application_deadline"])
                if deadline and deadline >= utc_now().date().isoformat()
            ],
            default=None,
        )
        project["students"] = [
            {
                "userId": student["student_id"],
                "name": student["full_name"],
                "skills": json.loads(student["skills_json"]),
                "joinedAt": student["updated_at"],
            }
            for student in connection.execute(
                """
                SELECT u.id AS student_id, u.full_name, a.skills_json, a.updated_at
                FROM applications a JOIN users u ON u.id = a.user_id
                WHERE a.project_id = ? AND a.status = 'Approved'
                ORDER BY a.updated_at
                """,
                (row["id"],),
            ).fetchall()
        ]
        project["solutions"] = [
            {
                "title": solution["title"],
                "description": solution["description"],
                "status": solution["status"],
                "studentName": solution["full_name"] or solution["sample_submitter"] or "Student",
                "submittedAt": solution["created_at"],
            }
            for solution in connection.execute(
                """
                SELECT s.title, s.description, s.status, s.sample_submitter, s.created_at,
                    u.full_name
                FROM solutions s LEFT JOIN users u ON u.id = s.user_id
                WHERE s.project_id = ? ORDER BY s.created_at DESC
                """,
                (row["id"],),
            ).fetchall()
        ]
        milestone_rows = connection.execute(
            """
            SELECT id, title, position, status, review_status, review_note,
                review_requested_at, reviewed_at
            FROM project_milestones WHERE project_id = ? ORDER BY position
            """,
            (row["id"],),
        ).fetchall()
        project["milestones"] = [
            {
                "id": milestone["id"],
                "title": milestone["title"],
                "position": milestone["position"],
                "status": milestone["status"],
                "reviewStatus": milestone["review_status"],
                "reviewNote": milestone["review_note"],
                "reviewRequestedAt": milestone["review_requested_at"],
                "reviewedAt": milestone["reviewed_at"],
            }
            for milestone in milestone_rows
        ]
        project["milestoneEvidence"] = [
            {
                "id": evidence["id"],
                "milestoneTitle": evidence["milestone_title"],
                "revision": evidence["revision"],
                "evidence": evidence["evidence"],
                "documentId": evidence["document_id"],
                "status": evidence["status"],
                "submittedBy": evidence["submitted_by"],
                "submittedAt": evidence["submitted_at"],
            }
            for evidence in connection.execute(
                """
                SELECT e.*, m.title AS milestone_title, u.full_name AS submitted_by
                FROM project_milestone_evidence e
                JOIN project_milestones m ON m.id = e.milestone_id
                LEFT JOIN users u ON u.id = e.submitted_by_user_id
                WHERE e.project_id = ?
                ORDER BY e.submitted_at DESC
                """,
                (row["id"],),
            ).fetchall()
        ]
        project["deliverables"] = [
            {
                "id": deliverable["id"],
                "title": deliverable["title"],
                "type": deliverable["deliverable_type"],
                "description": deliverable["description"],
                "final": bool(deliverable["is_final"]),
                "status": deliverable["status"],
                "portfolioShareable": bool(deliverable["portfolio_shareable"]),
                "documentId": deliverable["document_id"],
                "submittedBy": deliverable["submitted_by"],
                "submittedAt": deliverable["submitted_at"],
            }
            for deliverable in connection.execute(
                """
                SELECT d.*, u.full_name AS submitted_by
                FROM project_deliverables d LEFT JOIN users u ON u.id = d.submitted_by_user_id
                WHERE d.project_id = ? ORDER BY d.submitted_at DESC
                """,
                (row["id"],),
            ).fetchall()
        ]
        project["contributions"] = [
            {
                "id": contribution["id"],
                "studentId": contribution["user_id"],
                "studentName": contribution["full_name"],
                "type": contribution["contribution_type"],
                "title": contribution["title"],
                "summary": contribution["summary"],
                "verificationStatus": contribution["verification_status"],
                "createdAt": contribution["created_at"],
            }
            for contribution in connection.execute(
                """
                SELECT c.*, u.full_name FROM student_contributions c
                JOIN users u ON u.id = c.user_id
                WHERE c.project_id = ? ORDER BY
                    CASE c.verification_status WHEN 'Pending' THEN 0 ELSE 1 END,
                    c.created_at DESC LIMIT 50
                """,
                (row["id"],),
            ).fetchall()
        ]
        task_progress_rows = connection.execute(
            "SELECT status FROM project_tasks WHERE project_id = ?",
            (row["id"],),
        ).fetchall()
        completed_count = sum(milestone["status"] == "Completed" for milestone in milestone_rows)
        completed_count += sum(task["status"] == "Completed" for task in task_progress_rows)
        work_count = len(milestone_rows) + len(task_progress_rows)
        project["progress"] = round(100 * completed_count / work_count) if work_count else 0
        project["recentActivity"] = [
            {
                "eventType": activity["event_type"],
                "summary": activity["summary"],
                "createdAt": activity["created_at"],
            }
            for activity in connection.execute(
                """
                SELECT event_type, summary, created_at FROM project_activity
                WHERE project_id = ? ORDER BY created_at DESC LIMIT 5
                """,
                (row["id"],),
            ).fetchall()
        ]
        project["supervisors"] = [
            {"id": supervisor["id"], "name": supervisor["full_name"]}
            for supervisor in connection.execute(
                """
                SELECT u.id, u.full_name FROM project_supervisors s
                JOIN users u ON u.id = s.faculty_user_id
                WHERE s.project_id = ? AND s.removed_at IS NULL
                ORDER BY u.full_name
                """,
                (row["id"],),
            ).fetchall()
        ]
        project["supervisionRecords"] = [
            {
                "id": record["id"],
                "type": record["log_type"],
                "summary": record["summary"],
                "recommendations": record["recommendations"],
                "requiredActions": record["required_actions"],
                "meetingDate": record["meeting_date"],
                "followUpDate": record["follow_up_date"],
                "partnerVisible": bool(record["partner_visible"]),
                "private": bool(record["is_private"]),
                "createdAt": record["created_at"],
            }
            for record in connection.execute(
                """
                SELECT * FROM supervision_logs WHERE project_id = ?
                ORDER BY created_at DESC LIMIT 10
                """,
                (row["id"],),
            ).fetchall()
        ]
        rubric = connection.execute(
            "SELECT criteria_json FROM project_evaluation_rubrics WHERE project_id = ?",
            (row["id"],),
        ).fetchone()
        project["evaluationCriteria"] = (
            json.loads(rubric["criteria_json"]) if rubric else DEFAULT_EVALUATION_CRITERIA
        )
        project["finalEvaluations"] = [
            {
                "id": evaluation["id"],
                "revision": evaluation["revision"],
                "decision": evaluation["decision"],
                "feedback": evaluation["feedback"],
                "reasons": evaluation["reasons"],
                "rubric": json.loads(evaluation["rubric_json"]),
                "createdAt": evaluation["created_at"],
            }
            for evaluation in connection.execute(
                """
                SELECT * FROM final_evaluations WHERE project_id = ?
                ORDER BY revision DESC
                """,
                (row["id"],),
            ).fetchall()
        ]
        handoff = connection.execute(
            """
            SELECT id, status, handoff_date, partner_acknowledgement,
                partner_acknowledged_at, completed_at
            FROM project_handoffs WHERE project_id = ?
            ORDER BY created_at DESC LIMIT 1
            """,
            (row["id"],),
        ).fetchone()
        project["handoff"] = (
            {
                "id": handoff["id"],
                "status": handoff["status"],
                "date": handoff["handoff_date"],
                "partnerAcknowledgement": handoff["partner_acknowledgement"],
                "partnerAcknowledgedAt": handoff["partner_acknowledged_at"],
                "completedAt": handoff["completed_at"],
            }
            if handoff else None
        )
        project["partnerFeedback"] = [
            {
                "scores": json.loads(feedback["scores_json"]),
                "comments": feedback["comments"],
                "createdAt": feedback["created_at"],
            }
            for feedback in connection.execute(
                """
                SELECT scores_json, comments, created_at FROM partner_feedback
                WHERE project_id = ? ORDER BY created_at DESC
                """,
                (row["id"],),
            ).fetchall()
        ]
        project["openEscalations"] = connection.execute(
            "SELECT COUNT(*) FROM project_escalations WHERE project_id = ? AND status = 'Open'",
            (row["id"],),
        ).fetchone()[0]
        project["escalations"] = [
            {
                "id": escalation["id"],
                "category": escalation["category"],
                "details": escalation["details"],
                "createdAt": escalation["created_at"],
            }
            for escalation in connection.execute(
                """
                SELECT id, category, details, created_at FROM project_escalations
                WHERE project_id = ? AND status = 'Open' ORDER BY created_at DESC
                """,
                (row["id"],),
            ).fetchall()
        ]
        project["partnerMessages"] = [
            {
                "id": message["id"],
                "body": message["body"],
                "sender": message["full_name"],
                "mine": message["sender_user_id"] == faculty["id"],
                "createdAt": message["created_at"],
            }
            for message in connection.execute(
                """
                SELECT m.id, m.body, m.created_at, m.sender_user_id, u.full_name
                FROM partner_project_messages m
                JOIN users u ON u.id = m.sender_user_id
                WHERE m.project_id = ? ORDER BY m.created_at DESC LIMIT 10
                """,
                (row["id"],),
            ).fetchall()
        ]
        project["revisionRequests"] = (
            connection.execute(
                """
                SELECT COUNT(*) FROM project_milestone_evidence
                WHERE project_id = ? AND status = 'Changes requested'
                """,
                (row["id"],),
            ).fetchone()[0]
            + connection.execute(
                """
                SELECT COUNT(*) FROM project_deliverables
                WHERE project_id = ? AND status = 'Changes requested'
                """,
                (row["id"],),
            ).fetchone()[0]
            + connection.execute(
                """
                SELECT COUNT(*) FROM final_evaluations
                WHERE project_id = ? AND decision = 'Revision required'
                """,
                (row["id"],),
            ).fetchone()[0]
        )
        projects.append(project)

    submission_rows = connection.execute(
        """
        SELECT p.*, partner.full_name AS partner_name, coordinator.full_name AS coordinator_name
        FROM projects p
        LEFT JOIN users partner ON partner.id = p.owner_user_id
        LEFT JOIN users coordinator ON coordinator.id = p.coordinator_user_id
        WHERE p.owner_user_id IS NOT NULL
            AND p.submission_status = 'Published'
            AND EXISTS (
                SELECT 1 FROM project_supervisors s
                WHERE s.project_id = p.id AND s.faculty_user_id = ?
                    AND s.removed_at IS NULL
            )
        ORDER BY p.created_at DESC
        """,
        (faculty["id"],),
    ).fetchall()
    submissions = []
    for row in submission_rows:
        submission = project_from_row(row)
        submission["partnerName"] = row["partner_name"]
        submission["coordinatorName"] = row["coordinator_name"]
        submissions.append(submission)

    return jsonify(
        projects=projects,
        submissions=submissions,
        statistics={
            "assignedProjects": len(projects),
            "activeTeams": sum(
                project["applicationStats"]["accepted"] > 0 for project in projects
            ),
            "pendingMilestoneReviews": sum(
                project["pendingMilestoneReviews"] for project in projects
            ),
            "pendingDeliverableReviews": sum(
                project["pendingDeliverableReviews"] for project in projects
            ),
            "pendingContributionReviews": sum(
                project["pendingContributionReviews"] for project in projects
            ),
            "revisionRequests": sum(project["revisionRequests"] for project in projects),
            "completedProjects": sum(
                project["projectStatus"] == "Completed" for project in projects
            ),
            "upcomingDeadlines": sum(
                bool(project["upcomingDeadline"]) for project in projects
            ),
        },
    )


@app.post("/api/faculty/projects/<project_id>/milestones/<int:milestone_id>/decision")
def decide_project_milestone(project_id, milestone_id):
    faculty, _project, error = require_assigned_faculty_project(project_id)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", "")).strip()
    note = str(data.get("note", "")).strip()
    if decision not in {"Approved", "Request changes"}:
        return jsonify(error="Choose Approve or Request changes."), 400
    if decision == "Request changes" and not 3 <= len(note) <= 1000:
        return jsonify(error="Add feedback for the team (3–1,000 characters)."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        milestone = connection.execute(
            """
            SELECT m.review_status FROM project_milestones m
            JOIN projects p ON p.id = m.project_id
            WHERE m.id = ? AND m.project_id = ?
                AND p.submission_status = 'Published'
                AND p.project_status IN ('Active', 'Review requested')
            """,
            (milestone_id, project_id),
        ).fetchone()
        if milestone is None:
            connection.rollback()
            return jsonify(error="Milestone unavailable."), 404
        if milestone["review_status"] != "Pending":
            connection.rollback()
            return jsonify(error="There is no milestone waiting for review."), 409
        connection.execute(
            """
            UPDATE project_milestones SET review_status = ?, review_note = ?,
                reviewed_at = ?, reviewed_by_user_id = ?
            WHERE id = ? AND project_id = ?
            """,
            (
                decision if decision == "Approved" else "Changes requested",
                note or None,
                utc_text(),
                faculty["id"],
                milestone_id,
                project_id,
            ),
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Milestone review saved.", reviewStatus=decision), 200


@app.post("/api/faculty/projects/<project_id>/decision")
def decide_faculty_project(project_id):
    faculty, project_row, error = require_assigned_faculty_project(project_id)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", "")).strip()
    note = str(data.get("note", "")).strip()
    if decision not in {"Completed", "Return to team", "Terminated"}:
        return jsonify(error="Choose a valid project decision."), 400
    if decision == "Terminated" and not 10 <= len(note) <= 1000:
        return jsonify(error="Add a reason (10–1,000 characters)."), 400
    if decision == "Return to team" and not 3 <= len(note) <= 1000:
        return jsonify(error="Add feedback for the team (3–1,000 characters)."), 400

    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        project = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND submission_status = 'Published'",
            (project_id,),
        ).fetchone()
        if project is None:
            connection.rollback()
            return jsonify(error="Project unavailable."), 404
        status = project["project_status"]
        now = utc_text()

        if decision == "Completed":
            connection.rollback()
            return jsonify(
                error="Use the final evaluation workflow to approve outcomes and create a handoff."
            ), 409
        elif decision == "Return to team":
            if status != "Review requested":
                connection.rollback()
                return jsonify(error="There is no outcome waiting for review."), 409
            connection.execute(
                """
                UPDATE projects SET project_status = 'Active', completion_requested_at = NULL,
                    faculty_feedback = ?
                WHERE id = ?
                """,
                (note, project_id),
            )
        else:
            if status not in {"Active", "Review requested"}:
                connection.rollback()
                return jsonify(error="Only active projects can be terminated."), 409
            connection.execute(
                """
                UPDATE projects SET project_status = 'Terminated', completed_at = ?,
                    terminated_at = ?, terminated_by_user_id = ?, faculty_feedback = ?
                WHERE id = ?
                """,
                (now, now, faculty["id"], note, project_id),
            )

        if decision in {"Completed", "Terminated"}:
            connection.execute(
                """
                UPDATE applications SET status = 'Not selected', updated_at = ?
                WHERE project_id = ? AND status = 'Pending'
                """,
                (now, project_id),
            )
            participants = connection.execute(
                """
                SELECT user_id FROM applications WHERE project_id = ?
                UNION
                SELECT user_id FROM solutions WHERE project_id = ? AND user_id IS NOT NULL
                """,
                (project_id, project_id),
            ).fetchall()
            for participant in participants:
                update_user_retention(connection, participant["user_id"])
        if decision == "Terminated":
            summary = "Project terminated by faculty: " + note
            event_type = "project_terminated"
        elif decision == "Return to team":
            summary = "Faculty requested project outcome revisions: " + note
            event_type = "project_revision_requested"
        else:
            summary = "Faculty approved the final project outcome."
            event_type = "project_completed"
        record_project_activity(
            connection, project_id, faculty["id"], event_type, summary, "project", project_id
        )
        notify_project_members(
            connection,
            get_project_row(connection, project_id),
            faculty,
            event_type,
            "project",
            project_id,
            summary,
        )
        if project["owner_user_id"] is not None and decision in {"Terminated", "Completed"}:
            create_notification(
                connection,
                project["owner_user_id"],
                faculty,
                event_type,
                "project",
                project_id,
                "The project was terminated by its faculty supervisor."
                if decision == "Terminated"
                else "An approved project outcome is ready for partner handoff.",
            )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise

    messages = {
        "Completed": "Outcome approved and returned to the partner.",
        "Return to team": "Feedback sent back to the team.",
        "Terminated": "Project terminated. Applications are closed.",
    }
    return jsonify(message=messages[decision], status=decision), 200


@app.post("/api/coordinator/projects")
def create_project():
    user, error = require_coordinator()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    return insert_project(data, None, "strathmore", coordinator_user_id=user["id"])


@app.get("/api/coordinator/supervisors")
def list_faculty_assignments():
    _user, error = require_coordinator()
    if error:
        return error
    connection = get_db()
    faculty_rows = connection.execute(
        """
        SELECT DISTINCT u.id, u.full_name, u.email
        FROM users u LEFT JOIN user_roles r ON r.user_id = u.id
        WHERE r.role = 'faculty' OR lower(u.email) IN ({})
        ORDER BY u.full_name, u.email
        """.format(
            ", ".join("?" for _ in app.config.get("FACULTY_EMAILS", ())) or "NULL"
        ),
        tuple(sorted(app.config.get("FACULTY_EMAILS", ()))),
    ).fetchall()
    project_rows = connection.execute(
        """
        SELECT p.id, p.title, p.project_status, p.submission_status, p.discipline,
            u.id AS faculty_id, u.full_name AS faculty_name, u.email AS faculty_email,
            s.assigned_at
        FROM projects p
        LEFT JOIN project_supervisors s
            ON s.project_id = p.id AND s.removed_at IS NULL
        LEFT JOIN users u ON u.id = s.faculty_user_id
        WHERE p.submission_status = 'Published'
        ORDER BY p.created_at DESC, p.title, u.full_name
        """
    ).fetchall()
    projects = {}
    for row in project_rows:
        project = projects.setdefault(
            row["id"],
            {
                "id": row["id"],
                "title": row["title"],
                "projectStatus": row["project_status"],
                "submissionStatus": row["submission_status"],
                "discipline": row["discipline"],
                "supervisors": [],
            },
        )
        if row["faculty_id"] is not None:
            project["supervisors"].append(
                {
                    "id": row["faculty_id"],
                    "name": row["faculty_name"],
                    "email": row["faculty_email"],
                    "assignedAt": row["assigned_at"],
                }
            )
    return jsonify(
        faculty=[
            {"id": row["id"], "name": row["full_name"], "email": row["email"]}
            for row in faculty_rows
        ],
        projects=list(projects.values()),
    )


@app.post("/api/coordinator/projects/<project_id>/supervisors")
def assign_project_supervisor(project_id):
    coordinator, error = require_coordinator()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    try:
        faculty_user_id = int(data.get("facultyUserId"))
    except (TypeError, ValueError):
        return jsonify(error="Choose a registered faculty member."), 400
    connection = get_db()
    project = get_project_row(connection, project_id)
    faculty = connection.execute(
        "SELECT id, email, full_name FROM users WHERE id = ?",
        (faculty_user_id,),
    ).fetchone()
    if project is None:
        return jsonify(error="Project unavailable."), 404
    if project["submission_status"] != "Published":
        return jsonify(error="Publish the challenge before assigning a faculty supervisor."), 409
    if faculty is None or "faculty" not in account_roles(faculty):
        return jsonify(error="That account is not authorized as faculty."), 400
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO project_supervisors (
                project_id, faculty_user_id, assigned_by_user_id, assigned_at
            ) VALUES (?, ?, ?, ?)
            """,
            (project_id, faculty_user_id, coordinator["id"], now),
        )
        summary = "You were assigned to supervise " + project["title"] + "."
        create_notification(
            connection,
            faculty_user_id,
            coordinator,
            "faculty_project_assigned",
            "project",
            project_id,
            summary,
        )
        record_project_activity(
            connection,
            project_id,
            coordinator["id"],
            "faculty_assigned",
            faculty["full_name"] + " was assigned as a faculty supervisor.",
            "project",
            project_id,
        )
        connection.commit()
    except sqlite3.IntegrityError:
        connection.rollback()
        return jsonify(error="This faculty member is already assigned to the project."), 409
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Faculty supervisor assigned."), 201


@app.delete("/api/coordinator/projects/<project_id>/supervisors/<int:faculty_user_id>")
def remove_project_supervisor(project_id, faculty_user_id):
    coordinator, error = require_coordinator()
    if error:
        return error
    connection = get_db()
    project = get_project_row(connection, project_id)
    if project is None:
        return jsonify(error="Project unavailable."), 404
    try:
        connection.execute("BEGIN IMMEDIATE")
        assignment = connection.execute(
            """
            SELECT faculty_user_id FROM project_supervisors
            WHERE project_id = ? AND faculty_user_id = ? AND removed_at IS NULL
            """,
            (project_id, faculty_user_id),
        ).fetchone()
        if assignment is None:
            connection.rollback()
            return jsonify(error="Active assignment unavailable."), 404
        connection.execute(
            """
            UPDATE project_supervisors SET removed_at = ?
            WHERE project_id = ? AND faculty_user_id = ? AND removed_at IS NULL
            """,
            (utc_text(), project_id, faculty_user_id),
        )
        create_notification(
            connection,
            faculty_user_id,
            coordinator,
            "faculty_project_unassigned",
            "project",
            project_id,
            "Your supervision assignment for " + project["title"] + " was removed.",
        )
        record_project_activity(
            connection,
            project_id,
            coordinator["id"],
            "faculty_unassigned",
            "A faculty supervision assignment was removed.",
            "project",
            project_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Faculty assignment removed."), 200


@app.get("/api/coordinator/submissions")
def list_coordinator_submissions():
    _user, error = require_coordinator()
    if error:
        return error
    rows = get_db().execute(
        """
        SELECT p.*, u.full_name AS partner_name, u.email AS partner_email
        FROM projects p
        LEFT JOIN users u ON u.id = p.owner_user_id
        WHERE p.owner_user_id IS NOT NULL
            AND p.submission_status IN (
                'Pending', 'Under Review', 'Needs information', 'Approved', 'Declined'
            )
        ORDER BY CASE p.submission_status
            WHEN 'Pending' THEN 0 WHEN 'Needs information' THEN 1
            WHEN 'Under Review' THEN 2 WHEN 'Approved' THEN 3 ELSE 4 END,
            p.created_at DESC
        """
    ).fetchall()
    submissions = []
    for row in rows:
        item = project_from_row(row)
        item["partnerName"] = row["partner_name"]
        item["partnerEmail"] = row["partner_email"]
        item["submissionHistory"] = [
            {
                "status": history["status"],
                "note": history["note"],
                "createdAt": history["created_at"],
            }
            for history in get_db().execute(
                """
                SELECT status, note, created_at FROM partner_submission_status_history
                WHERE project_id = ? ORDER BY created_at, id
                """,
                (row["id"],),
            ).fetchall()
        ]
        item["submissionDocuments"] = [
            {
                "id": document["id"],
                "name": document["original_name"],
                "createdAt": document["created_at"],
            }
            for document in get_db().execute(
                """
                SELECT id, original_name, created_at FROM partner_submission_documents
                WHERE project_id = ? ORDER BY created_at
                """,
                (row["id"],),
            ).fetchall()
        ]
        submissions.append(item)
    return jsonify(submissions=submissions)


@app.post("/api/coordinator/submissions/<project_id>/decision")
def decide_coordinator_submission(project_id):
    user, error = require_coordinator()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", "")).strip()
    valid_decisions = {
        "Under Review", "Needs information", "Approved", "Published", "Declined"
    }
    if decision not in valid_decisions:
        return jsonify(error="Choose a valid submission review status."), 400
    note = str(data.get("note", "")).strip()
    if decision in {"Needs information", "Declined"} and not 5 <= len(note) <= 2000:
        return jsonify(error="Add feedback between 5 and 2,000 characters."), 400

    connection = get_db()
    allowed_previous = {
        "Under Review": {"Pending", "Needs information", "Under Review"},
        "Needs information": {"Pending", "Under Review", "Approved"},
        "Approved": {"Pending", "Under Review", "Approved", "Needs information"},
        "Published": {"Pending", "Under Review", "Approved", "Needs information"},
        "Declined": {"Pending", "Under Review", "Approved", "Needs information"},
    }
    try:
        connection.execute("BEGIN IMMEDIATE")
        project = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND owner_user_id IS NOT NULL",
            (project_id,),
        ).fetchone()
        if project is None or project["submission_status"] not in allowed_previous[decision]:
            connection.rollback()
            return jsonify(error="Submission unavailable for this review action."), 404

        if decision == "Published":
            fields = {
                "shortName": str(data.get("shortName", project["short_name"])).strip(),
                "title": str(data.get("title", project["title"])).strip(),
                "source": str(data.get("source", project["source"])).strip(),
                "description": str(data.get("description", project["description"])).strip(),
                "impact": str(data.get("impact", project["impact"])).strip(),
                "stage": str(data.get("stage", project["stage"])).strip(),
                "discipline": str(data.get("discipline", project["discipline"])).strip(),
                "skillsRequired": data.get("skillsRequired"),
            }
            try:
                skills = parse_skills(
                    fields["skillsRequired"]
                    if fields["skillsRequired"] is not None
                    else json.loads(project["skills_required_json"])
                )
                capacity = int(data.get("capacity", project["capacity"]))
            except (ValueError, TypeError):
                connection.rollback()
                return jsonify(error="Enter valid challenge details."), 400
            if not fields["shortName"] or len(fields["shortName"]) > 32:
                connection.rollback()
                return jsonify(error="Enter a short name (32 characters max)."), 400
            if any(
                not value or len(value) > 500
                for key, value in fields.items()
                if isinstance(value, str) and key != "discipline"
            ) or len(fields["discipline"]) > 100 or not skills:
                connection.rollback()
                return jsonify(error="Complete all challenge details."), 400
            if capacity < 2 or capacity > 8:
                connection.rollback()
                return jsonify(error="Team size must be 2–8."), 400
            now = utc_text()
            connection.execute(
                """
                UPDATE projects SET short_name = ?, title = ?, source = ?, description = ?, impact = ?,
                    skills_required_json = ?, stage = ?, capacity = ?, discipline = ?,
                    submission_status = 'Published', submission_feedback = ?,
                    submission_reviewed_by_user_id = ?, submission_reviewed_at = ?,
                    published_at = ?, completed_at = NULL, project_status = 'Active',
                    coordinator_user_id = ?, completion_requested_at = NULL, completion_note = NULL,
                    faculty_feedback = NULL
                WHERE id = ?
                """,
                (
                    fields["shortName"], fields["title"], fields["source"], fields["description"],
                    fields["impact"], json.dumps(skills), fields["stage"], capacity,
                    fields["discipline"], note, user["id"], now, now, user["id"], project_id,
                ),
            )
            message = "Challenge published to students."
        else:
            now = utc_text()
            connection.execute(
                """
                UPDATE projects SET submission_status = ?, submission_feedback = ?,
                    submission_reviewed_by_user_id = ?, submission_reviewed_at = ?
                WHERE id = ?
                """,
                (decision, note, user["id"], now, project_id),
            )
            message = {
                "Under Review": "Submission marked under review.",
                "Needs information": "Additional information requested.",
                "Approved": "Partner submission approved for publication.",
                "Declined": "Submission declined with feedback.",
            }[decision]
        connection.execute(
            """
            INSERT INTO partner_submission_status_history (
                project_id, status, note, actor_user_id, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (project_id, decision, note, user["id"], now),
        )
        create_notification(
            connection,
            project["owner_user_id"],
            user,
            "partner_submission_status",
            "project",
            project_id,
            "Your challenge submission is now " + decision + "."
            + ((" " + note) if note else ""),
        )
        if decision == "Published":
            notify_matching_students(
                connection, user, get_project_row(connection, project_id)
            )
        record_project_activity(
            connection,
            project_id,
            user["id"],
            "partner_submission_" + decision.lower().replace(" ", "_"),
            "Coordinator updated partner submission status to " + decision + ".",
            "project",
            project_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message=message, status=decision)


@app.post("/api/partner/projects")
def create_partner_project():
    user, error = require_partner()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    university_id = str(data.get("universityId", "")).strip()
    if university_id not in PROJECT_UNIVERSITY_IDS:
        return jsonify(error="Choose a supported university."), 400
    return insert_project(data, user["id"], university_id, "Pending")


@app.post("/api/partner/projects/<project_id>/submission-response")
def respond_to_partner_submission_request(project_id):
    partner, error = require_partner()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    response_text = str(data.get("response", "")).strip()
    if not 10 <= len(response_text) <= 2000:
        return jsonify(error="Add a response between 10 and 2,000 characters."), 400
    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        project = connection.execute(
            """
            SELECT id, title, submission_status, submission_reviewed_by_user_id
            FROM projects WHERE id = ? AND owner_user_id = ?
            """,
            (project_id, partner["id"]),
        ).fetchone()
        if project is None:
            connection.rollback()
            return jsonify(error="Submission unavailable."), 404
        if project["submission_status"] != "Needs information":
            connection.rollback()
            return jsonify(error="There is no outstanding information request for this submission."), 409
        now = utc_text()
        connection.execute(
            """
            INSERT INTO partner_submission_status_history (
                project_id, status, note, actor_user_id, created_at
            ) VALUES (?, 'Needs information', ?, ?, ?)
            """,
            (
                project_id,
                "Partner response: " + response_text,
                partner["id"],
                now,
            ),
        )
        if project["submission_reviewed_by_user_id"]:
            create_notification(
                connection,
                project["submission_reviewed_by_user_id"],
                partner,
                "partner_submission_response",
                "project",
                project_id,
                "The partner provided information requested for " + project["title"] + ".",
            )
        record_project_activity(
            connection,
            project_id,
            partner["id"],
            "partner_submission_response",
            "The partner responded to a coordinator information request.",
            "project",
            project_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Additional information sent to the coordinator."), 201


def partner_submission_status(status):
    return {
        "Pending": "Received",
        "Needs information": "Additional Information Required",
    }.get(status, status)


def partner_project_summary(connection, project, partner_id):
    project_id = project["id"]
    tasks = connection.execute(
        "SELECT status FROM project_tasks WHERE project_id = ?",
        (project_id,),
    ).fetchall()
    milestones = connection.execute(
        "SELECT id, title, status FROM project_milestones WHERE project_id = ? ORDER BY position",
        (project_id,),
    ).fetchall()
    completed = sum(row["status"] == "Completed" for row in tasks)
    completed += sum(row["status"] == "Completed" for row in milestones)
    total = len(tasks) + len(milestones)
    handoff = connection.execute(
        """
        SELECT id, status, handoff_date, handoff_notes, partner_acknowledgement,
            partner_acknowledged_at, completed_at
        FROM project_handoffs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1
        """,
        (project_id,),
    ).fetchone()
    approved_deliverables = []
    if handoff:
        approved_deliverables = [
            {
                "id": row["id"],
                "title": row["title"],
                "type": row["deliverable_type"],
                "description": row["description"],
                "documentId": row["document_id"],
                "submittedAt": row["submitted_at"],
            }
            for row in connection.execute(
                """
                SELECT d.id, d.title, d.deliverable_type, d.description,
                    d.document_id, d.submitted_at
                FROM project_deliverables d
                WHERE d.project_id = ? AND d.status = 'Approved' AND d.is_final = 1
                    AND d.id IN (
                        SELECT value FROM json_each(
                            (SELECT approved_deliverables_json FROM project_handoffs
                             WHERE id = ?)
                        )
                    )
                ORDER BY d.submitted_at
                """,
                (project_id, handoff["id"]),
            ).fetchall()
        ]
    progress_updates = connection.execute(
        """
        SELECT l.summary, l.recommendations, l.required_actions, l.created_at
        FROM supervision_logs l
        WHERE l.project_id = ? AND l.partner_visible = 1 AND l.is_private = 0
        ORDER BY l.created_at DESC LIMIT 20
        """,
        (project_id,),
    ).fetchall()
    return {
        "id": project_id,
        "title": project["title"],
        "shortName": project["short_name"] or project["title"],
        "discipline": project["discipline"],
        "summary": project["description"],
        "problem": project["problem"],
        "expectedOutcomes": project["expected_outcomes"],
        "opportunityType": project["opportunity_type"],
        "submissionStatus": partner_submission_status(project["submission_status"]),
        "submissionFeedback": project["submission_feedback"],
        "submissionReviewedAt": project["submission_reviewed_at"],
        "projectStatus": project["project_status"],
        "projectProgress": round(100 * completed / total) if total else 0,
        "milestones": [
            {"title": row["title"], "status": row["status"]}
            for row in milestones
        ],
        "approvedDeliverables": approved_deliverables,
        "handoff": (
            {
                "status": handoff["status"],
                "date": handoff["handoff_date"],
                "acknowledgement": handoff["partner_acknowledgement"],
                "acknowledgedAt": handoff["partner_acknowledged_at"],
                "completedAt": handoff["completed_at"],
            }
            if handoff else None
        ),
        "progressUpdates": [
            {
                "summary": row["summary"],
                "recommendations": row["recommendations"],
                "actions": row["required_actions"],
                "createdAt": row["created_at"],
            }
            for row in progress_updates
        ],
        "createdAt": project["created_at"],
        "publishedAt": project["published_at"],
    }


@app.get("/api/partner/dashboard")
def partner_dashboard():
    partner, error = require_partner()
    if error:
        return error
    connection = get_db()
    project_rows = connection.execute(
        "SELECT * FROM projects WHERE owner_user_id = ? ORDER BY created_at DESC",
        (partner["id"],),
    ).fetchall()
    projects = []
    for project in project_rows:
        summary = partner_project_summary(connection, project, partner["id"])
        summary["submissionHistory"] = [
            {
                "status": partner_submission_status(row["status"]),
                "note": row["note"],
                "createdAt": row["created_at"],
            }
            for row in connection.execute(
                """
                SELECT status, note, created_at FROM partner_submission_status_history
                WHERE project_id = ? ORDER BY created_at, id
                """,
                (project["id"],),
            ).fetchall()
        ]
        summary["documents"] = [
            {
                "id": row["id"],
                "name": row["original_name"],
                "createdAt": row["created_at"],
            }
            for row in connection.execute(
                """
                SELECT id, original_name, created_at FROM partner_submission_documents
                WHERE project_id = ? AND owner_user_id = ? ORDER BY created_at
                """,
                (project["id"], partner["id"]),
            ).fetchall()
        ]
        summary["partnerFeedback"] = [
            {
                "scores": json.loads(row["scores_json"]),
                "comments": row["comments"],
                "createdAt": row["created_at"],
            }
            for row in connection.execute(
                """
                SELECT scores_json, comments, created_at FROM partner_feedback
                WHERE project_id = ? AND partner_user_id = ? ORDER BY created_at DESC
                """,
                (project["id"], partner["id"]),
            ).fetchall()
        ]
        summary["messages"] = [
            {
                "id": row["id"],
                "sender": row["sender_name"],
                "senderRole": row["sender_role"],
                "body": row["body"],
                "createdAt": row["created_at"],
            }
            for row in connection.execute(
                """
                SELECT m.id, m.body, m.created_at, u.full_name AS sender_name,
                    CASE WHEN m.sender_user_id = ? THEN 'partner'
                        WHEN EXISTS (
                            SELECT 1 FROM user_roles r
                            WHERE r.user_id = m.sender_user_id AND r.role = 'faculty'
                        ) THEN 'faculty' ELSE 'coordinator' END AS sender_role
                FROM partner_project_messages m
                JOIN users u ON u.id = m.sender_user_id
                WHERE m.project_id = ? ORDER BY m.created_at
                """,
                (partner["id"], project["id"]),
            ).fetchall()
        ]
        projects.append(summary)
    return jsonify(projects=projects)


@app.post("/api/partner/projects/<project_id>/submission-documents")
def upload_partner_submission_document(project_id):
    partner, error = require_partner()
    if error:
        return error
    connection = get_db()
    project = connection.execute(
        """
        SELECT id, submission_status FROM projects
        WHERE id = ? AND owner_user_id = ?
        """,
        (project_id, partner["id"]),
    ).fetchone()
    if project is None:
        return jsonify(error="Submission unavailable."), 404
    if project["submission_status"] in {"Published", "Declined"}:
        return jsonify(error="Documents can only be added while the submission is under review."), 409
    upload = request.files.get("file")
    if upload is None:
        return jsonify(error="Select a supporting document."), 400
    try:
        original_name, suffix, content = validate_project_document(upload)
    except ValueError as validation_error:
        return jsonify(error=str(validation_error)), 400
    used = connection.execute(
        "SELECT COALESCE(SUM(size_bytes), 0) FROM partner_submission_documents WHERE project_id = ?",
        (project_id,),
    ).fetchone()[0]
    if used + len(content) > MAX_PROJECT_STORAGE_SIZE:
        return jsonify(error="This submission has reached its 100 MB document limit."), 413
    document_id = uuid.uuid4().hex
    storage_key = uuid.uuid4().hex + suffix
    storage_dir = Path(app.config["PROJECT_DOCUMENT_DIR"]).resolve()
    storage_dir.mkdir(parents=True, exist_ok=True)
    destination = storage_dir / storage_key
    try:
        with destination.open("xb") as document_file:
            document_file.write(content)
        connection.execute(
            """
            INSERT INTO partner_submission_documents (
                id, project_id, owner_user_id, original_name, storage_key,
                content_type, size_bytes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                document_id, project_id, partner["id"], original_name, storage_key,
                PROJECT_DOCUMENT_TYPES[suffix], len(content), utc_text(),
            ),
        )
        connection.commit()
    except (OSError, sqlite3.Error):
        connection.rollback()
        if destination.exists():
            destination.unlink()
        raise
    return jsonify(id=document_id, message="Supporting document uploaded securely."), 201


@app.get("/api/partner/projects/<project_id>/submission-documents/<document_id>/download")
def download_partner_submission_document(project_id, document_id):
    user = get_user()
    if user is None:
        return jsonify(error="Sign in to access this document."), 401
    role = session.get("active_role")
    if role not in {"partner", "coordinator"}:
        return jsonify(error="This submission document is not available to your role."), 403
    row = get_db().execute(
        """
        SELECT d.original_name, d.storage_key FROM partner_submission_documents d
        JOIN projects p ON p.id = d.project_id
        WHERE d.id = ? AND d.project_id = ?
            AND (? = 'coordinator' OR p.owner_user_id = ?)
        """,
        (document_id, project_id, role, user["id"]),
    ).fetchone()
    if row is None:
        return jsonify(error="Submission document unavailable."), 404
    return send_from_directory(
        Path(app.config["PROJECT_DOCUMENT_DIR"]).resolve(),
        row["storage_key"],
        as_attachment=True,
        download_name=row["original_name"],
    )


@app.route("/api/projects/<project_id>/partner-channel", methods=["GET", "POST"])
def partner_project_channel(project_id):
    user = get_user()
    if user is None:
        return jsonify(error="Sign in to access this project channel."), 401
    role = session.get("active_role")
    connection = get_db()
    project = connection.execute(
        "SELECT * FROM projects WHERE id = ?",
        (project_id,),
    ).fetchone()
    if project is None:
        return jsonify(error="Project unavailable."), 404
    authorized = (
        role == "coordinator"
        or (
            role == "faculty"
            and faculty_assigned_to_project(connection, project_id, user["id"])
        )
        or (role == "partner" and project["owner_user_id"] == user["id"])
    )
    if not authorized:
        return jsonify(error="Partner channel access is not authorized."), 403
    if request.method == "GET":
        rows = connection.execute(
            """
            SELECT m.id, m.body, m.created_at, m.sender_user_id, u.full_name
            FROM partner_project_messages m
            JOIN users u ON u.id = m.sender_user_id
            WHERE m.project_id = ? ORDER BY m.created_at
            """,
            (project_id,),
        ).fetchall()
        return jsonify(
            messages=[
                {
                    "id": row["id"],
                    "body": row["body"],
                    "sender": row["full_name"],
                    "mine": row["sender_user_id"] == user["id"],
                    "createdAt": row["created_at"],
                }
                for row in rows
            ]
        )
    data = request.get_json(silent=True) or {}
    body = str(data.get("body", "")).strip()
    if not 3 <= len(body) <= 2000:
        return jsonify(error="Messages must be 3–2,000 characters."), 400
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO partner_project_messages (id, project_id, sender_user_id, body, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (uuid.uuid4().hex, project_id, user["id"], body, now),
        )
        if role == "partner" and project["submission_status"] == "Needs information":
            connection.execute(
                """
                UPDATE projects SET submission_status = 'Under Review',
                    submission_reviewed_at = ?, submission_feedback = ?
                WHERE id = ?
                """,
                (now, body, project_id),
            )
            connection.execute(
                """
                INSERT INTO partner_submission_status_history (
                    project_id, status, note, actor_user_id, created_at
                ) VALUES (?, 'Under Review', ?, ?, ?)
                """,
                (project_id, body, user["id"], now),
            )
        if role == "partner":
            recipients = {
                row["faculty_user_id"]
                for row in connection.execute(
                    """
                    SELECT faculty_user_id FROM project_supervisors
                    WHERE project_id = ? AND removed_at IS NULL
                    """,
                    (project_id,),
                ).fetchall()
            }
            if project["coordinator_user_id"] is not None:
                recipients.add(project["coordinator_user_id"])
        else:
            recipients = {project["owner_user_id"]} if project["owner_user_id"] else set()
        for recipient_id in recipients:
            create_notification(
                connection,
                recipient_id,
                user,
                "partner_project_message",
                "project",
                project_id,
                "New partner channel message for " + project["title"] + ".",
            )
        record_project_activity(
            connection,
            project_id,
            user["id"],
            "partner_channel_message",
            "A project partner channel message was sent.",
            "project",
            project_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Partner channel message sent."), 201


@app.post("/api/partner/projects/<project_id>/handoff/acknowledge")
def acknowledge_project_handoff(project_id):
    partner, error = require_partner()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    acknowledgement = str(data.get("acknowledgement", "")).strip()
    if not 3 <= len(acknowledgement) <= 2000:
        return jsonify(error="Add acknowledgement notes between 3 and 2,000 characters."), 400
    connection = get_db()
    project = connection.execute(
        "SELECT * FROM projects WHERE id = ? AND owner_user_id = ?",
        (project_id, partner["id"]),
    ).fetchone()
    if project is None:
        return jsonify(error="Partner project unavailable."), 404
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        handoff = connection.execute(
            """
            SELECT id FROM project_handoffs
            WHERE project_id = ? AND status = 'Awaiting partner'
            ORDER BY created_at DESC LIMIT 1
            """,
            (project_id,),
        ).fetchone()
        if handoff is None:
            connection.rollback()
            return jsonify(error="There is no approved outcome awaiting acknowledgement."), 409
        connection.execute(
            """
            UPDATE project_handoffs SET status = 'Completed',
                partner_acknowledgement = ?, partner_acknowledged_at = ?, completed_at = ?
            WHERE id = ?
            """,
            (acknowledgement, now, now, handoff["id"]),
        )
        connection.execute(
            """
            UPDATE projects SET project_status = 'Completed', completed_at = ?
            WHERE id = ?
            """,
            (now, project_id),
        )
        summary = "Partner acknowledged the approved project handoff."
        record_completed_team_outcome(
            connection, project, "handoff", handoff["id"], True
        )
        record_project_activity(
            connection, project_id, partner["id"], "partner_handoff_completed",
            summary, "handoff", handoff["id"],
        )
        notify_project_members(
            connection, get_project_row(connection, project_id), partner,
            "partner_handoff_completed", "handoff", handoff["id"], summary,
        )
        participants = connection.execute(
            """
            SELECT user_id FROM applications WHERE project_id = ?
            UNION
            SELECT user_id FROM solutions WHERE project_id = ? AND user_id IS NOT NULL
            """,
            (project_id, project_id),
        ).fetchall()
        for participant in participants:
            update_user_retention(connection, participant["user_id"])
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Handoff acknowledged and recorded."), 200


@app.get("/api/partner/projects/<project_id>/deliverables/<deliverable_id>/download")
def download_partner_approved_deliverable(project_id, deliverable_id):
    partner, error = require_partner()
    if error:
        return error
    connection = get_db()
    handoff = connection.execute(
        """
        SELECT approved_deliverables_json FROM project_handoffs h
        JOIN projects p ON p.id = h.project_id
        WHERE h.project_id = ? AND p.owner_user_id = ?
            AND h.status IN ('Awaiting partner', 'Completed')
        ORDER BY h.created_at DESC LIMIT 1
        """,
        (project_id, partner["id"]),
    ).fetchone()
    if handoff is None or deliverable_id not in json.loads(
        handoff["approved_deliverables_json"]
    ):
        return jsonify(error="Approved handoff deliverable unavailable."), 404
    document = connection.execute(
        """
        SELECT d.document_id, f.original_name, f.storage_key
        FROM project_deliverables d
        JOIN project_documents f ON f.id = d.document_id
        WHERE d.id = ? AND d.project_id = ? AND d.status = 'Approved' AND d.is_final = 1
        """,
        (deliverable_id, project_id),
    ).fetchone()
    if document is None:
        return jsonify(error="The approved deliverable has no downloadable file."), 404
    return send_from_directory(
        Path(app.config["PROJECT_DOCUMENT_DIR"]).resolve(),
        document["storage_key"],
        as_attachment=True,
        download_name=document["original_name"],
    )


@app.post("/api/partner/projects/<project_id>/feedback")
def submit_partner_feedback(project_id):
    partner, error = require_partner()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    scores = data.get("scores")
    comments = str(data.get("comments", "")).strip()
    score_keys = {
        "relevance", "usefulness", "clarity", "feasibility", "impact", "satisfaction"
    }
    if not isinstance(scores, dict) or set(scores) != score_keys or any(
        isinstance(scores[key], bool)
        or not isinstance(scores[key], int)
        or not 1 <= scores[key] <= 5
        for key in score_keys
    ):
        return jsonify(error="Provide a 1–5 score for every partner feedback criterion."), 400
    if not 3 <= len(comments) <= 2000:
        return jsonify(error="Add comments between 3 and 2,000 characters."), 400
    connection = get_db()
    project = connection.execute(
        "SELECT * FROM projects WHERE id = ? AND owner_user_id = ?",
        (project_id, partner["id"]),
    ).fetchone()
    if project is None:
        return jsonify(error="Partner project unavailable."), 404
    handoff = connection.execute(
        """
        SELECT id, approved_deliverables_json FROM project_handoffs
        WHERE project_id = ? AND status IN ('Awaiting partner', 'Completed')
        ORDER BY created_at DESC LIMIT 1
        """,
        (project_id,),
    ).fetchone()
    if handoff is None:
        return jsonify(error="Partner feedback is available after academic approval and handoff."), 409
    deliverable_id = str(data.get("deliverableId", "")).strip()
    if not deliverable_id or deliverable_id not in json.loads(
        handoff["approved_deliverables_json"]
    ):
        return jsonify(error="Choose a deliverable approved for this handoff."), 400
    deliverable = connection.execute(
        """
        SELECT id FROM project_deliverables
        WHERE id = ? AND project_id = ? AND status = 'Approved' AND is_final = 1
        """,
        (deliverable_id, project_id),
    ).fetchone()
    if deliverable is None:
        return jsonify(error="Approved final deliverable unavailable."), 404
    feedback_id = uuid.uuid4().hex
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO partner_feedback (
                id, handoff_id, project_id, partner_user_id, deliverable_id,
                scores_json, comments, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                feedback_id, handoff["id"], project_id, partner["id"],
                deliverable_id, json.dumps(scores), comments, utc_text(),
            ),
        )
        notify_project_members(
            connection, get_project_row(connection, project_id), partner,
            "partner_feedback", "deliverable", deliverable_id,
            "The partner submitted feedback on an approved deliverable.",
        )
        record_project_activity(
            connection, project_id, partner["id"], "partner_feedback",
            "Partner feedback was recorded separately from academic evaluation.",
            "deliverable", deliverable_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Partner feedback recorded.", id=feedback_id), 201


@app.route("/api/faculty/projects/<project_id>/supervision", methods=["GET", "POST"])
def faculty_project_supervision(project_id):
    faculty, project, error = require_assigned_faculty_project(project_id)
    if error:
        return error
    connection = get_db()
    if request.method == "GET":
        rows = connection.execute(
            """
            SELECT l.*, u.full_name AS supervisor_name FROM supervision_logs l
            JOIN users u ON u.id = l.supervisor_user_id
            WHERE l.project_id = ? ORDER BY l.created_at DESC
            """,
            (project_id,),
        ).fetchall()
        return jsonify(
            records=[
                {
                    "id": row["id"],
                    "type": row["log_type"],
                    "summary": row["summary"],
                    "recommendations": row["recommendations"],
                    "requiredActions": row["required_actions"],
                    "meetingDate": row["meeting_date"],
                    "followUpDate": row["follow_up_date"],
                    "partnerVisible": bool(row["partner_visible"]),
                    "private": bool(row["is_private"]),
                    "supervisor": row["supervisor_name"],
                    "createdAt": row["created_at"],
                }
                for row in rows
            ]
        )
    data = request.get_json(silent=True) or {}
    log_type = str(data.get("type", "Review")).strip()
    allowed_types = {"Meeting", "Review", "Guidance", "Risk", "Announcement", "Note"}
    summary = str(data.get("summary", "")).strip()
    recommendations = str(data.get("recommendations", "")).strip()
    required_actions = str(data.get("requiredActions", "")).strip()
    meeting_date = str(data.get("meetingDate", "")).strip() or None
    follow_up_date = str(data.get("followUpDate", "")).strip() or None
    is_private = data.get("private") is True
    partner_visible = data.get("partnerVisible") is True
    if log_type not in allowed_types:
        return jsonify(error="Choose a valid supervision record type."), 400
    if not 10 <= len(summary) <= 3000:
        return jsonify(error="Add a summary between 10 and 3,000 characters."), 400
    if len(recommendations) > 2000 or len(required_actions) > 2000:
        return jsonify(error="Recommendations and actions must be 2,000 characters or fewer."), 400
    if is_private and partner_visible:
        return jsonify(error="Private faculty notes cannot be visible to partners."), 400
    if meeting_date:
        try:
            parsed_meeting_date = datetime.fromisoformat(meeting_date.replace("Z", "+00:00"))
        except ValueError:
            return jsonify(error="Use an ISO date/time for the meeting date."), 400
        if parsed_meeting_date.tzinfo is None:
            return jsonify(error="Meeting date/time must include a timezone."), 400
    if follow_up_date:
        try:
            parsed_follow_up = date.fromisoformat(follow_up_date)
        except ValueError:
            return jsonify(error="Use YYYY-MM-DD for the follow-up date."), 400
        if parsed_follow_up.isoformat() != follow_up_date:
            return jsonify(error="Use YYYY-MM-DD for the follow-up date."), 400
    if log_type == "Meeting" and not meeting_date:
        return jsonify(error="Add a date and time for the supervision meeting."), 400

    record_id = uuid.uuid4().hex
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO supervision_logs (
                id, project_id, supervisor_user_id, log_type, summary,
                recommendations, required_actions, meeting_date, follow_up_date,
                partner_visible, is_private, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_id, project_id, faculty["id"], log_type, summary,
                recommendations, required_actions, meeting_date, follow_up_date,
                int(partner_visible), int(is_private), now,
            ),
        )
        if not is_private:
            record_project_activity(
                connection,
                project_id,
                faculty["id"],
                "supervision_" + log_type.lower(),
                "Faculty shared a " + log_type.lower() + " update.",
                "supervision",
                record_id,
            )
            notify_project_members(
                connection,
                project,
                faculty,
                "supervision_update",
                "supervision",
                record_id,
                "Your supervisor shared project guidance.",
            )
        if partner_visible and project["owner_user_id"] is not None:
            create_notification(
                connection,
                project["owner_user_id"],
                faculty,
                "partner_progress_update",
                "project",
                project_id,
                "A faculty-approved project progress update is available.",
            )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Supervision record saved.", id=record_id), 201


@app.get("/api/faculty/projects/<project_id>/evaluation")
def get_faculty_project_evaluation(project_id):
    _faculty, _project, error = require_assigned_faculty_project(project_id)
    if error:
        return error
    connection = get_db()
    rubric = connection.execute(
        "SELECT criteria_json FROM project_evaluation_rubrics WHERE project_id = ?",
        (project_id,),
    ).fetchone()
    evaluations = connection.execute(
        """
        SELECT e.*, u.full_name AS faculty_name FROM final_evaluations e
        JOIN users u ON u.id = e.faculty_user_id
        WHERE e.project_id = ? ORDER BY e.revision DESC
        """,
        (project_id,),
    ).fetchall()
    return jsonify(
        criteria=json.loads(rubric["criteria_json"]) if rubric else DEFAULT_EVALUATION_CRITERIA,
        evaluations=[
            {
                "id": row["id"],
                "revision": row["revision"],
                "decision": row["decision"],
                "rubric": json.loads(row["rubric_json"]),
                "feedback": row["feedback"],
                "reasons": row["reasons"],
                "reviewer": row["faculty_name"],
                "createdAt": row["created_at"],
            }
            for row in evaluations
        ],
    )


@app.put("/api/faculty/projects/<project_id>/evaluation-rubric")
def update_faculty_project_rubric(project_id):
    faculty, _project, error = require_assigned_faculty_project(project_id)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    criteria = data.get("criteria")
    if not isinstance(criteria, list) or not 3 <= len(criteria) <= 15:
        return jsonify(error="Configure between 3 and 15 assessment criteria."), 400
    normalized = []
    seen = set()
    for criterion in criteria:
        if not isinstance(criterion, dict):
            return jsonify(error="Each rubric criterion must be an object."), 400
        criterion_id = str(criterion.get("id", "")).strip()
        label = str(criterion.get("label", "")).strip()
        max_score = criterion.get("maxScore")
        if (
            not criterion_id
            or len(criterion_id) > 40
            or not criterion_id.replace("_", "").replace("-", "").isalnum()
            or criterion_id in seen
            or not 3 <= len(label) <= 100
            or isinstance(max_score, bool)
            or not isinstance(max_score, int)
            or not 1 <= max_score <= 100
        ):
            return jsonify(error="Rubric criteria need unique IDs, labels, and valid maximum scores."), 400
        normalized.append(
            {"id": criterion_id, "label": label, "maxScore": max_score}
        )
        seen.add(criterion_id)
    connection = get_db()
    connection.execute(
        """
        INSERT INTO project_evaluation_rubrics (
            project_id, criteria_json, updated_by_user_id, updated_at
        ) VALUES (?, ?, ?, ?)
        ON CONFLICT(project_id) DO UPDATE SET criteria_json = excluded.criteria_json,
            updated_by_user_id = excluded.updated_by_user_id, updated_at = excluded.updated_at
        """,
        (project_id, json.dumps(normalized), faculty["id"], utc_text()),
    )
    connection.commit()
    return jsonify(message="Final evaluation rubric saved.", criteria=normalized), 200


@app.post("/api/faculty/projects/<project_id>/evaluation")
def submit_faculty_project_evaluation(project_id):
    faculty, _project, error = require_assigned_faculty_project(project_id)
    if error:
        return error
    data = request.get_json(silent=True) or {}
    decision = str(data.get("decision", "")).strip()
    feedback = str(data.get("feedback", "")).strip()
    reasons = str(data.get("reasons", "")).strip()
    scores = data.get("scores")
    if decision not in {"Approved", "Revision required", "Rejected"}:
        return jsonify(error="Choose an approved final review decision."), 400
    if not 10 <= len(feedback) <= 4000:
        return jsonify(error="Add written feedback between 10 and 4,000 characters."), 400
    if decision == "Rejected" and not 10 <= len(reasons) <= 2000:
        return jsonify(error="Document the rejection reason (10–2,000 characters)."), 400
    if decision == "Revision required" and len(feedback) < 20:
        return jsonify(error="Provide clear revision guidance (at least 20 characters)."), 400
    connection = get_db()
    rubric_row = connection.execute(
        "SELECT criteria_json FROM project_evaluation_rubrics WHERE project_id = ?",
        (project_id,),
    ).fetchone()
    criteria = json.loads(rubric_row["criteria_json"]) if rubric_row else DEFAULT_EVALUATION_CRITERIA
    if not isinstance(scores, dict) or set(scores) != {item["id"] for item in criteria}:
        return jsonify(error="Score each configured assessment criterion."), 400
    rubric_scores = []
    for criterion in criteria:
        score = scores.get(criterion["id"])
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            return jsonify(error="Assessment scores must be numeric."), 400
        if not 0 <= score <= criterion["maxScore"]:
            return jsonify(error="Each assessment score must be within its configured range."), 400
        rubric_scores.append(
            {
                "id": criterion["id"],
                "label": criterion["label"],
                "score": score,
                "maxScore": criterion["maxScore"],
            }
        )
    evaluation_id = uuid.uuid4().hex
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        project = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND submission_status = 'Published'",
            (project_id,),
        ).fetchone()
        if project is None or project["project_status"] != "Review requested":
            connection.rollback()
            return jsonify(error="The project must have a final outcome awaiting review."), 409
        approved_deliverables = connection.execute(
            """
            SELECT id FROM project_deliverables
            WHERE project_id = ? AND is_final = 1 AND status = 'Approved'
            ORDER BY submitted_at
            """,
            (project_id,),
        ).fetchall()
        if not approved_deliverables:
            connection.rollback()
            return jsonify(error="Approve at least one final deliverable before final evaluation."), 409
        revision = connection.execute(
            "SELECT COALESCE(MAX(revision), 0) + 1 FROM final_evaluations WHERE project_id = ?",
            (project_id,),
        ).fetchone()[0]
        connection.execute(
            """
            INSERT INTO final_evaluations (
                id, project_id, revision, faculty_user_id, decision,
                rubric_json, feedback, reasons, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                evaluation_id, project_id, revision, faculty["id"], decision,
                json.dumps(rubric_scores), feedback, reasons, now,
            ),
        )
        if decision == "Approved":
            deliverable_ids = [row["id"] for row in approved_deliverables]
            has_partner = project["owner_user_id"] is not None
            handoff_id = uuid.uuid4().hex
            handoff_status = "Awaiting partner" if has_partner else "Internal completed"
            connection.execute(
                """
                INSERT INTO project_handoffs (
                    id, project_id, evaluation_id, status, handoff_date,
                    approved_deliverables_json, handoff_notes, completed_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    handoff_id, project_id, evaluation_id, handoff_status,
                    now[:10], json.dumps(deliverable_ids), feedback,
                    None if has_partner else now, now,
                ),
            )
            connection.execute(
                """
                UPDATE projects SET project_status = ?, completed_at = ?,
                    faculty_feedback = ?
                WHERE id = ?
                """,
                (
                    "Awaiting partner" if has_partner else "Completed",
                    None if has_partner else now,
                    feedback,
                    project_id,
                ),
            )
            if has_partner:
                create_notification(
                    connection,
                    project["owner_user_id"],
                    faculty,
                    "approved_deliverable_available",
                    "handoff",
                    handoff_id,
                    "Faculty approved the final outcome; approved deliverables are ready for handoff.",
                )
            record_completed_team_outcome(
                connection, project, "evaluation", evaluation_id, not has_partner
            )
            event_type = "final_evaluation_approved"
            message = (
                "Academic outcome approved and sent for partner handoff."
                if has_partner else "Academic outcome approved; internal project completion recorded."
            )
        elif decision == "Revision required":
            connection.execute(
                """
                UPDATE projects SET project_status = 'Active',
                    completion_requested_at = NULL, faculty_feedback = ?
                WHERE id = ?
                """,
                (feedback, project_id),
            )
            revised_rows = connection.execute(
                """
                SELECT id FROM project_deliverables
                WHERE project_id = ? AND is_final = 1 AND status = 'Approved'
                """,
                (project_id,),
            ).fetchall()
            connection.execute(
                """
                UPDATE project_deliverables SET status = 'Changes requested',
                    feedback = ?, reviewed_by_user_id = ?, reviewed_at = ?
                WHERE project_id = ? AND is_final = 1 AND status = 'Approved'
                """,
                (feedback, faculty["id"], now, project_id),
            )
            for deliverable in revised_rows:
                snapshot_project_deliverable(connection, deliverable["id"], project_id)
            event_type = "final_evaluation_revision"
            message = "Revision request sent to the student team."
        else:
            connection.execute(
                """
                UPDATE projects SET project_status = 'Rejected', completed_at = ?,
                    faculty_feedback = ?
                WHERE id = ?
                """,
                (now, reasons, project_id),
            )
            participants = connection.execute(
                """
                SELECT user_id FROM applications WHERE project_id = ?
                UNION
                SELECT user_id FROM solutions WHERE project_id = ? AND user_id IS NOT NULL
                """,
                (project_id, project_id),
            ).fetchall()
            for participant in participants:
                update_user_retention(connection, participant["user_id"])
            event_type = "final_evaluation_rejected"
            message = "Final outcome rejected with documented reasons."
        if decision == "Approved" and not project["owner_user_id"]:
            participants = connection.execute(
                """
                SELECT user_id FROM applications WHERE project_id = ?
                UNION
                SELECT user_id FROM solutions WHERE project_id = ? AND user_id IS NOT NULL
                """,
                (project_id, project_id),
            ).fetchall()
            for participant in participants:
                update_user_retention(connection, participant["user_id"])
        record_project_activity(
            connection, project_id, faculty["id"], event_type,
            "Faculty final evaluation: " + decision + ".", "evaluation", evaluation_id,
        )
        notify_project_members(
            connection, get_project_row(connection, project_id), faculty,
            event_type, "evaluation", evaluation_id,
            "Final evaluation decision: " + decision + ". " + feedback,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(
        message=message,
        id=evaluation_id,
        decision=decision,
        handoffStatus=handoff_status if decision == "Approved" else None,
    ), 201


@app.route("/api/projects/<project_id>/escalations", methods=["GET", "POST"])
def project_escalations(project_id):
    user = get_user()
    if user is None:
        return jsonify(error="Sign in to access project escalations."), 401
    role = session.get("active_role")
    connection = get_db()
    if role == "partner":
        project = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND owner_user_id = ?",
            (project_id, user["id"]),
        ).fetchone()
        if project is None:
            return jsonify(error="Partner project unavailable."), 404
    else:
        _user, project, error = require_project_context(project_id)
        if error:
            return error
    if request.method == "GET":
        query = """
            SELECT e.*, u.full_name AS reporter_name
            FROM project_escalations e JOIN users u ON u.id = e.reporter_user_id
            WHERE e.project_id = ?
        """
        parameters = [project_id]
        if role in {"student", "partner"}:
            query += " AND e.reporter_user_id = ?"
            parameters.append(user["id"])
        rows = connection.execute(
            query + " ORDER BY e.created_at DESC", parameters
        ).fetchall()
        return jsonify(
            escalations=[
                {
                    "id": row["id"],
                    "category": row["category"],
                    "details": row["details"],
                    "status": row["status"],
                    "resolutionNote": row["resolution_note"],
                    "reporter": row["reporter_name"],
                    "createdAt": row["created_at"],
                    "resolvedAt": row["resolved_at"],
                }
                for row in rows
            ]
        )
    data = request.get_json(silent=True) or {}
    category = str(data.get("category", "")).strip()
    details = str(data.get("details", "")).strip()
    categories = {
        "Inactive project", "Missed deadline", "Team conflict",
        "Missing deliverables", "Supervision difficulties",
        "Partner concern", "Other",
    }
    if category not in categories or not 10 <= len(details) <= 2000:
        return jsonify(error="Choose an escalation type and add details between 10 and 2,000 characters."), 400
    escalation_id = uuid.uuid4().hex
    now = utc_text()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO project_escalations (
                id, project_id, reporter_user_id, category, details, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (escalation_id, project_id, user["id"], category, details, now),
        )
        recipient_ids = {
            row["faculty_user_id"]
            for row in connection.execute(
                """
                SELECT faculty_user_id FROM project_supervisors
                WHERE project_id = ? AND removed_at IS NULL
                """,
                (project_id,),
            ).fetchall()
        }
        if project["coordinator_user_id"] is not None:
            recipient_ids.add(project["coordinator_user_id"])
        for recipient_id in recipient_ids:
            create_notification(
                connection, recipient_id, user, "project_escalation",
                "escalation", escalation_id,
                "A project escalation was raised: " + category + ".",
            )
        record_project_activity(
            connection, project_id, user["id"], "project_escalation",
            "A project escalation was raised: " + category + ".",
            "escalation", escalation_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Project escalation submitted for human review.", id=escalation_id), 201


@app.post("/api/projects/<project_id>/escalations/<escalation_id>/resolve")
def resolve_project_escalation(project_id, escalation_id):
    user = get_user()
    if user is None:
        return jsonify(error="Sign in to resolve project escalations."), 401
    role = session.get("active_role")
    if role == "coordinator":
        project = get_db().execute(
            "SELECT * FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
        if project is None:
            return jsonify(error="Project unavailable."), 404
    elif role == "faculty":
        _faculty, project, error = require_assigned_faculty_project(project_id)
        if error:
            return error
    else:
        return jsonify(error="Only a coordinator or assigned faculty supervisor can resolve escalations."), 403
    note = str((request.get_json(silent=True) or {}).get("resolutionNote", "")).strip()
    if not 10 <= len(note) <= 2000:
        return jsonify(error="Add resolution notes between 10 and 2,000 characters."), 400
    connection = get_db()
    try:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            """
            UPDATE project_escalations SET status = 'Resolved',
                resolution_note = ?, resolved_by_user_id = ?, resolved_at = ?
            WHERE id = ? AND project_id = ? AND status = 'Open'
            """,
            (note, user["id"], utc_text(), escalation_id, project_id),
        )
        if cursor.rowcount == 0:
            connection.rollback()
            return jsonify(error="Open escalation unavailable."), 404
        escalation = connection.execute(
            "SELECT reporter_user_id FROM project_escalations WHERE id = ?",
            (escalation_id,),
        ).fetchone()
        create_notification(
            connection, escalation["reporter_user_id"], user, "project_escalation_resolved",
            "escalation", escalation_id,
            "Your project escalation has been reviewed and resolved.",
        )
        record_project_activity(
            connection, project_id, user["id"], "project_escalation_resolved",
            "A project escalation was resolved.", "escalation", escalation_id,
        )
        connection.commit()
    except sqlite3.Error:
        connection.rollback()
        raise
    return jsonify(message="Escalation resolution recorded."), 200


def parse_project_discovery_fields(data):
    opportunity_type = str(
        data.get("opportunityType", "Partner-sponsored challenges")
    ).strip()
    if opportunity_type not in SUBMISSION_CATEGORIES:
        raise ValueError("Choose a valid opportunity category.")
    fields = {
        "discipline": str(data.get("discipline", "")).strip(),
        "problem": str(data.get("problem", "")).strip(),
        "objectives": str(data.get("objectives", "")).strip(),
        "expectedOutcomes": str(data.get("expectedOutcomes", "")).strip(),
        "eligibility": str(data.get("eligibility", "")).strip(),
        "durationEstimate": str(data.get("durationEstimate", "")).strip(),
        "resourcesRequired": str(data.get("resourcesRequired", "")).strip(),
        "applicationDeadline": str(data.get("applicationDeadline", "")).strip(),
    }
    limits = {
        "discipline": 100,
        "problem": 2000,
        "objectives": 2000,
        "expectedOutcomes": 1500,
        "eligibility": 1000,
        "durationEstimate": 100,
        "resourcesRequired": 1000,
        "applicationDeadline": 10,
    }
    for field, value in fields.items():
        if len(value) > limits[field]:
            raise ValueError(field + " is too long.")
    if fields["applicationDeadline"]:
        try:
            parsed_deadline = date.fromisoformat(fields["applicationDeadline"])
        except ValueError as validation_error:
            raise ValueError("Use YYYY-MM-DD for the application deadline.") from validation_error
        if parsed_deadline.isoformat() != fields["applicationDeadline"]:
            raise ValueError("Use YYYY-MM-DD for the application deadline.")
    fields["opportunityType"] = opportunity_type
    fields["rolesAvailable"] = parse_skills(data.get("rolesAvailable"))
    return fields


def insert_project(
    data,
    owner_user_id,
    university_id,
    submission_status="Published",
    coordinator_user_id=None,
):
    short_name = str(data.get("shortName", "")).strip()
    fields = {
        "title": str(data.get("title", "")).strip(),
        "source": str(data.get("source", "")).strip(),
        "description": str(data.get("description", "")).strip(),
        "impact": str(data.get("impact", "")).strip(),
        "stage": str(data.get("stage", "")).strip(),
    }
    try:
        skills = parse_skills(data.get("skillsRequired"))
        capacity = int(data.get("capacity", 0))
    except (ValueError, TypeError):
        return jsonify(error="Enter valid skills and team size."), 400
    try:
        discovery_fields = parse_project_discovery_fields(data)
    except ValueError as validation_error:
        return jsonify(error=str(validation_error)), 400
    if not short_name or len(short_name) > 32:
        return jsonify(error="Enter a short project name (32 characters max)."), 400
    if any(not value or len(value) > 500 for value in fields.values()) or not skills:
        return jsonify(error="Complete all challenge details."), 400
    if capacity < 2 or capacity > 8:
        return jsonify(error="Team size must be 2–8."), 400
    project_id = "project-" + uuid.uuid4().hex
    connection = get_db()
    connection.execute(
        """
        INSERT INTO projects
        (id, short_name, university_id, owner_user_id, title, source, description, impact,
         skills_required_json, stage, capacity, members_json, created_at, submission_status,
         published_at, coordinator_user_id, opportunity_type, problem, objectives,
         expected_outcomes, eligibility, duration_estimate, resources_required,
         application_deadline, roles_available_json, discipline)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            project_id,
            short_name,
            university_id,
            owner_user_id,
            fields["title"],
            fields["source"],
            fields["description"],
            fields["impact"],
            json.dumps(skills),
            fields["stage"],
            capacity,
            utc_text(),
            submission_status,
            utc_text() if submission_status == "Published" else None,
            coordinator_user_id,
            discovery_fields["opportunityType"],
            discovery_fields["problem"],
            discovery_fields["objectives"],
            discovery_fields["expectedOutcomes"],
            discovery_fields["eligibility"],
            discovery_fields["durationEstimate"],
            discovery_fields["resourcesRequired"],
            discovery_fields["applicationDeadline"] or None,
            json.dumps(discovery_fields["rolesAvailable"]),
            discovery_fields["discipline"],
        ),
    )
    connection.execute(
        "UPDATE projects SET template_key = ? WHERE id = ?",
        (
            template_key_for_opportunity_type(discovery_fields["opportunityType"]),
            project_id,
        ),
    )
    if owner_user_id is not None:
        connection.execute(
            """
            INSERT INTO partner_submission_status_history (
                project_id, status, actor_user_id, created_at
            ) VALUES (?, ?, ?, ?)
            """,
            (project_id, submission_status, owner_user_id, utc_text()),
        )
        submitter = connection.execute(
            "SELECT id, full_name FROM users WHERE id = ?",
            (owner_user_id,),
        ).fetchone()
        for coordinator in connection.execute(
            "SELECT id, email FROM users"
        ).fetchall():
            if "coordinator" in account_roles(coordinator):
                create_notification(
                    connection,
                    coordinator["id"],
                    submitter,
                    "partner_submission_received",
                    "project",
                    project_id,
                    "A new partner challenge is awaiting review.",
                )
    connection.commit()
    message = "Problem sent to coordinators." if submission_status == "Pending" else "Challenge created."
    return jsonify(message=message, projectId=project_id), 201


@app.post("/api/account/delete")
def delete_account():
    user = get_user()
    if user is None:
        return jsonify(error="Sign in with a verified Strathmore account."), 401
    data = request.get_json(silent=True) or {}
    if data.get("confirm") is not True:
        return jsonify(error="Confirm account deletion."), 400
    connection = get_db()
    connection.execute("BEGIN IMMEDIATE")
    projects = connection.execute(
        "SELECT id, members_json FROM projects"
    ).fetchall()
    for project in projects:
        members = [
            member
            for member in json.loads(project["members_json"])
            if member.get("userId") != user["id"]
        ]
        if len(members) != len(json.loads(project["members_json"])):
            connection.execute(
                "UPDATE projects SET members_json = ? WHERE id = ?",
                (json.dumps(members), project["id"]),
            )
    connection.execute("DELETE FROM user_roles WHERE user_id = ?", (user["id"],))
    connection.execute("DELETE FROM users WHERE id = ?", (user["id"],))
    connection.commit()
    session.clear()
    return jsonify(message="Account and application data deleted."), 200


@app.errorhandler(sqlite3.Error)
def handle_database_error(error):
    app.logger.exception("Database operation failed.")
    return jsonify(error="Database unavailable. Try again later."), 500


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("SOLVE_PORT", "5000")), debug=False)
