import hashlib
import io
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import solve_server


class AccountAndApplicationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        solve_server.app.config.update(
            TESTING=True,
            DATABASE=str(Path(self.temp_dir.name) / "solve-test.sqlite3"),
            COORDINATOR_EMAILS={"coordinator@strathmore.edu"},
            FACULTY_EMAILS=set(),
            PARTNER_EMAILS=set(),
            ALLOW_UNVERIFIED_LOGIN=False,
            PROJECT_DOCUMENT_DIR=str(Path(self.temp_dir.name) / "project-documents"),
        )
        solve_server.init_database(solve_server.app.config["DATABASE"])
        self.mail_tokens = []
        self.mail_patch = patch.object(
            solve_server,
            "send_verification_email",
            side_effect=lambda _email, token: self.mail_tokens.append(token),
        )
        self.mail_patch.start()
        self.addCleanup(self.mail_patch.stop)
        self.addCleanup(self.temp_dir.cleanup)
        self.client = solve_server.app.test_client()
        self.csrf = self.csrf_for(self.client)

    def csrf_for(self, client):
        response = client.get("/api/csrf")
        self.assertEqual(response.status_code, 200)
        return response.get_json()["token"]

    def post(self, client, path, body, token=None):
        return client.post(
            path,
            json=body,
            headers={"X-CSRF-Token": token or self.csrf},
        )

    @staticmethod
    def application_letter():
        sentence = (
            "I bring research and design skills, and would interview students, test an "
            "initial approach, and refine it through feedback."
        )
        return " ".join([sentence] * 10)

    def register(self, email="student@strathmore.edu", client=None, **overrides):
        client = client or self.client
        token = self.csrf if client is self.client else self.csrf_for(client)
        body = {
            "fullName": "Test Student",
            "email": email,
            "admissionNumber": "TEST001",
            "faculty": "Faculty of Information Technology",
            "programme": "BSc Informatics",
            "skills": ["Research", "Product design"],
            "password": "a-secure-test-password",
            "consent": True,
        }
        body.update(overrides)
        response = self.post(client, "/api/auth/register", body, token)
        return response, token

    def verify_and_login(self, client, email, csrf, role=None):
        token = self.mail_tokens[-1]
        response = self.post(client, "/api/auth/verify", {"token": token}, csrf)
        self.assertEqual(response.status_code, 200)
        credentials = {"email": email, "password": "a-secure-test-password"}
        if role:
            credentials["role"] = role
        response = self.post(
            client,
            "/api/auth/login",
            credentials,
            csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()["csrfToken"]

    def assign_faculty(self, email, project_id):
        with solve_server.app.app_context():
            connection = solve_server.get_db()
            faculty = connection.execute(
                "SELECT id FROM users WHERE email = ?", (email,)
            ).fetchone()
            self.assertIsNotNone(faculty)
            connection.execute(
                """
                INSERT OR IGNORE INTO project_supervisors
                    (project_id, faculty_user_id, assigned_by_user_id, assigned_at)
                VALUES (?, ?, NULL, ?)
                """,
                (project_id, faculty["id"], solve_server.utc_text()),
            )
            connection.commit()

    def test_registration_requires_strathmore_domain_consent_and_verification(self):
        response, _token = self.register(email="student@example.com")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.mail_tokens, [])

        response, _token = self.register(consent=False)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.mail_tokens, [])

        with patch.object(solve_server, "APP_ENV", "development"), patch.dict(
            solve_server.app.config,
            {"EMAIL_MODE": "console", "SMTP_HOST": ""},
        ):
            response, _token = self.register()
        self.assertEqual(response.status_code, 201, response.get_json())
        self.assertIn("No email was sent in local mode", response.get_json()["message"])
        self.assertEqual(len(self.mail_tokens), 1)

        with solve_server.app.app_context():
            user = solve_server.get_db().execute(
                "SELECT password_hash, verification_token_hash, email_verified FROM users WHERE email = ?",
                ("student@strathmore.edu",),
            ).fetchone()
            self.assertNotEqual(user["password_hash"], "a-secure-test-password")
            self.assertNotEqual(user["verification_token_hash"], self.mail_tokens[0])
            self.assertEqual(
                user["verification_token_hash"],
                hashlib.sha256(self.mail_tokens[0].encode("utf-8")).hexdigest(),
            )
            self.assertEqual(user["email_verified"], 0)

        response = self.post(
            self.client,
            "/api/auth/login",
            {
                "email": "student@strathmore.edu",
                "password": "a-secure-test-password",
                "role": "student",
            },
        )
        self.assertEqual(response.status_code, 403)

        response = self.post(
            self.client,
            "/api/auth/verify",
            {"token": self.mail_tokens[0]},
        )
        self.assertEqual(response.status_code, 200)
        response = self.post(
            self.client,
            "/api/auth/verify",
            {"token": self.mail_tokens[0]},
        )
        self.assertEqual(response.status_code, 400)

    def test_one_account_can_switch_only_to_assigned_roles(self):
        email = "multi-role@strathmore.edu"
        response, csrf = self.register(email=email)
        self.assertEqual(response.status_code, 201)
        response = self.post(
            self.client,
            "/api/auth/verify",
            {"token": self.mail_tokens[-1]},
            csrf,
        )
        self.assertEqual(response.status_code, 200)

        with solve_server.app.app_context():
            user = solve_server.get_db().execute(
                "SELECT id FROM users WHERE email = ?",
                (email,),
            ).fetchone()
            solve_server.get_db().executemany(
                "INSERT INTO user_roles (user_id, role) VALUES (?, ?)",
                [(user["id"], role) for role in ("faculty", "partner", "coordinator")],
            )
            solve_server.get_db().commit()

        for role in ("student", "faculty", "partner", "coordinator"):
            with self.subTest(role=role):
                response = self.post(
                    self.client,
                    "/api/auth/login",
                    {
                        "email": email,
                        "password": "a-secure-test-password",
                        "role": role,
                    },
                    csrf,
                )
                self.assertEqual(response.status_code, 200, response.get_json())
                self.assertEqual(response.get_json()["user"]["role"], role)
                csrf = response.get_json()["csrfToken"]

                if role == "student":
                    self.assertEqual(self.client.get("/api/applications").status_code, 200)
                elif role == "coordinator":
                    self.assertEqual(
                        self.client.get("/api/coordinator/applications").status_code,
                        200,
                    )
                else:
                    self.assertEqual(self.client.get("/api/applications").status_code, 403)

    def test_console_resend_explains_that_no_email_is_sent(self):
        with patch.object(solve_server, "APP_ENV", "development"), patch.dict(
            solve_server.app.config,
            {"EMAIL_MODE": "console", "SMTP_HOST": ""},
        ):
            response, csrf = self.register()
            self.assertEqual(response.status_code, 201)
            response = self.post(
                self.client,
                "/api/auth/resend-verification",
                {"email": "student@strathmore.edu"},
                csrf,
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("printed in the server console", response.get_json()["message"])
        self.assertIn("No email is sent in local mode", response.get_json()["message"])

    def test_unverified_sign_in_is_preview_only_and_never_allowed_in_production(self):
        response, csrf = self.register()
        self.assertEqual(response.status_code, 201)

        with patch.object(solve_server, "APP_ENV", "development"), patch.dict(
            solve_server.app.config,
            {"ALLOW_UNVERIFIED_LOGIN": True},
        ):
            response = self.post(
                self.client,
                "/api/auth/login",
                {
                    "email": "student@strathmore.edu",
                    "password": "a-secure-test-password",
                    "role": "student",
                },
                csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())
            self.assertFalse(response.get_json()["user"]["emailVerified"])
            self.assertEqual(self.client.get("/api/me").status_code, 200)

        production_client = solve_server.app.test_client()
        production_csrf = self.csrf_for(production_client)
        with patch.object(solve_server, "APP_ENV", "production"), patch.dict(
            solve_server.app.config,
            {"ALLOW_UNVERIFIED_LOGIN": True},
        ):
            response = self.post(
                production_client,
                "/api/auth/login",
                {"email": "student@strathmore.edu", "password": "a-secure-test-password"},
                production_csrf,
            )
        self.assertEqual(response.status_code, 403)

    def test_role_selection_matches_allowlist_and_blocks_student_routes(self):
        role_accounts = {
            "faculty": "faculty@strathmore.edu",
            "partner": "partner@strathmore.edu",
        }
        solve_server.app.config.update(
            FACULTY_EMAILS={role_accounts["faculty"]},
            PARTNER_EMAILS={role_accounts["partner"]},
        )

        for role, email in role_accounts.items():
            with self.subTest(role=role):
                client = solve_server.app.test_client()
                csrf = self.csrf_for(client)
                response, csrf = self.register(email=email, client=client)
                self.assertEqual(response.status_code, 201)

                response = self.post(
                    client,
                    "/api/auth/verify",
                    {"token": self.mail_tokens[-1]},
                    csrf,
                )
                self.assertEqual(response.status_code, 200)

                response = self.post(
                    client,
                    "/api/auth/login",
                    {
                        "email": email,
                        "password": "a-secure-test-password",
                        "role": "coordinator",
                    },
                    csrf,
                )
                self.assertEqual(response.status_code, 403)
                self.assertEqual(client.get("/api/me").status_code, 401)

                response = self.post(
                    client,
                    "/api/auth/login",
                    {
                        "email": email,
                        "password": "a-secure-test-password",
                        "role": role,
                    },
                    csrf,
                )
                self.assertEqual(response.status_code, 200, response.get_json())
                self.assertEqual(response.get_json()["user"]["role"], role)
                csrf = response.get_json()["csrfToken"]

                response = self.post(
                    client,
                    "/api/applications",
                    {
                        "projectId": "farm-market",
                        "skills": ["Research"],
                        "motivation": "I want to contribute to the research work.",
                    },
                    csrf,
                )
                self.assertEqual(response.status_code, 403)
                self.assertEqual(client.get("/api/projects").status_code, 200)

                response = self.post(
                    client,
                    "/api/account/delete",
                    {"confirm": True},
                    csrf,
                )
                self.assertEqual(response.status_code, 200)

    def test_coordinator_assigns_short_names_and_projects_return_them(self):
        coordinator = solve_server.app.test_client()
        csrf = self.csrf_for(coordinator)
        response, csrf = self.register(
            email="coordinator@strathmore.edu",
            client=coordinator,
            fullName="Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            csrf,
            role="coordinator",
        )

        projects = coordinator.get("/api/projects").get_json()["projects"]
        short_names = {project["id"]: project["shortName"] for project in projects}
        self.assertEqual(
            {key: short_names[key] for key in ("farm-market", "access-map", "waste-loop")},
            {
                "farm-market": "Invictus",
                "access-map": "Champions",
                "waste-loop": "Elites",
            },
        )

        project = {
            "shortName": "Launch",
            "title": "A full project title",
            "source": "Community challenge",
            "description": "A problem to solve.",
            "impact": "A positive outcome.",
            "skillsRequired": ["Research"],
            "stage": "Problem discovery",
            "capacity": 4,
        }
        response = self.post(
            coordinator,
            "/api/coordinator/projects",
            {key: value for key, value in project.items() if key != "shortName"},
            csrf,
        )
        self.assertEqual(response.status_code, 400)

        response = self.post(
            coordinator,
            "/api/coordinator/projects",
            project,
            csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        projects = coordinator.get("/api/projects").get_json()["projects"]
        created = next(item for item in projects if item["id"] == response.get_json()["projectId"])
        self.assertEqual(created["shortName"], "Launch")
        self.assertEqual(created["title"], "A full project title")

    def test_database_migration_adds_short_names_to_existing_sample_projects(self):
        legacy_path = Path(self.temp_dir.name) / "legacy.sqlite3"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.execute(
                """
                CREATE TABLE projects (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    source TEXT NOT NULL,
                    description TEXT NOT NULL,
                    impact TEXT NOT NULL,
                    skills_required_json TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    capacity INTEGER NOT NULL,
                    members_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    completed_at TEXT
                )
                """
            )
            connection.execute(
                """
                INSERT INTO projects
                (id, title, source, description, impact, skills_required_json, stage, capacity, members_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "farm-market",
                    "Help small farms reach local buyers",
                    "Sample",
                    "Problem",
                    "Impact",
                    "[]",
                    "Problem discovery",
                    4,
                    "[]",
                    "2026-01-01T00:00:00+00:00",
                ),
            )
            connection.commit()
        finally:
            connection.close()

        solve_server.init_database(legacy_path)
        connection = sqlite3.connect(legacy_path)
        try:
            short_name = connection.execute(
                "SELECT short_name FROM projects WHERE id = ?",
                ("farm-market",),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(short_name, "Invictus")

    def test_partner_reviews_solutions_after_student_acceptance(self):
        partner = solve_server.app.test_client()
        partner_csrf = self.csrf_for(partner)
        response, partner_csrf = self.register(
            email="partner@strathmore.edu",
            client=partner,
            fullName="Project Partner",
            admissionNumber="PARTNER001",
        )
        self.assertEqual(response.status_code, 201)
        response = self.post(
            partner,
            "/api/auth/verify",
            {"token": self.mail_tokens[-1]},
            partner_csrf,
        )
        self.assertEqual(response.status_code, 200)
        with solve_server.app.app_context():
            partner_user = solve_server.get_db().execute(
                "SELECT id FROM users WHERE email = ?",
                ("partner@strathmore.edu",),
            ).fetchone()
            solve_server.get_db().execute(
                "INSERT INTO user_roles (user_id, role) VALUES (?, 'partner')",
                (partner_user["id"],),
            )
            solve_server.get_db().commit()
        response = self.post(
            partner,
            "/api/auth/login",
            {
                "email": "partner@strathmore.edu",
                "password": "a-secure-test-password",
                "role": "partner",
            },
            partner_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        partner_csrf = response.get_json()["csrfToken"]

        partner_projects = partner.get("/api/projects").get_json()["projects"]
        self.assertEqual(
            {project["id"] for project in partner_projects},
            {"farm-market", "access-map", "waste-loop"},
        )
        farm_project = next(
            item for item in partner_projects if item["id"] == "farm-market"
        )
        farm_members_before = farm_project["members"]
        sample_solutions = partner.get("/api/partner/solutions").get_json()["solutions"]
        self.assertEqual(len(sample_solutions), 3)
        self.assertTrue(all(solution["isSample"] for solution in sample_solutions))
        response = self.post(
            partner,
            "/api/partner/solutions/sample-solution-farm-market/decision",
            {"decision": "Accepted"},
            partner_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        farm_project = next(
            item for item in partner.get("/api/projects").get_json()["projects"]
            if item["id"] == "farm-market"
        )
        self.assertEqual(farm_project["members"], farm_members_before)

        project = {
            "universityId": "usiu-africa",
            "shortName": "Campus Link",
            "title": "Improve student transport information",
            "source": "Student services",
            "description": "Help students find reliable transport options.",
            "impact": "Make daily commutes easier to plan.",
            "skillsRequired": ["Research", "Design"],
            "stage": "Problem discovery",
            "capacity": 4,
        }
        response = self.post(partner, "/api/partner/projects", project, partner_csrf)
        self.assertEqual(response.status_code, 201, response.get_json())
        project_id = response.get_json()["projectId"]
        uploaded = next(
            item for item in partner.get("/api/projects").get_json()["projects"]
            if item["id"] == project_id
        )
        self.assertEqual(uploaded["universityId"], "usiu-africa")
        self.assertTrue(uploaded["acceptsSolutions"])
        self.assertEqual(uploaded["submissionStatus"], "Received")

        coordinator = solve_server.app.test_client()
        coordinator_csrf = self.csrf_for(coordinator)
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            client=coordinator,
            fullName="Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        coordinator_csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )
        submissions = coordinator.get("/api/coordinator/submissions").get_json()["submissions"]
        self.assertTrue(any(item["id"] == project_id for item in submissions))
        response = self.post(
            coordinator,
            f"/api/coordinator/submissions/{project_id}/decision",
            {
                "decision": "Needs information",
                "note": "Please clarify the expected access needs for this challenge.",
            },
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        partner_submission = next(
            item for item in partner.get("/api/partner/dashboard").get_json()["projects"]
            if item["id"] == project_id
        )
        self.assertEqual(partner_submission["submissionStatus"], "Additional Information Required")
        response = self.post(
            partner,
            f"/api/partner/projects/{project_id}/submission-response",
            {
                "response": "The expected users include campus visitors and students who need accessible routes."
            },
            partner_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        self.assertTrue(
            any(
                item["kind"] == "partner_submission_response"
                for item in coordinator.get("/api/notifications").get_json()["notifications"]
            )
        )
        refreshed_submission = next(
            item for item in coordinator.get("/api/coordinator/submissions").get_json()["submissions"]
            if item["id"] == project_id
        )
        self.assertTrue(
            any(
                item["note"].startswith("Partner response:")
                for item in refreshed_submission["submissionHistory"]
            )
        )
        response = self.post(
            coordinator,
            f"/api/coordinator/submissions/{project_id}/decision",
            {
                "decision": "Published",
                "shortName": project["shortName"],
                "title": project["title"],
                "source": project["source"],
                "description": project["description"],
                "impact": project["impact"],
                "skillsRequired": project["skillsRequired"],
                "stage": project["stage"],
                "capacity": project["capacity"],
            },
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(
            self.client.get("/api/coordinator/submissions").status_code,
            401,
        )

        solve_server.app.config["FACULTY_EMAILS"] = {"faculty@strathmore.edu"}
        faculty = solve_server.app.test_client()
        faculty_csrf = self.csrf_for(faculty)
        response, faculty_csrf = self.register(
            email="faculty@strathmore.edu",
            client=faculty,
            fullName="Faculty Supervisor",
        )
        self.assertEqual(response.status_code, 201)
        faculty_csrf = self.verify_and_login(
            faculty,
            "faculty@strathmore.edu",
            faculty_csrf,
            role="faculty",
        )
        self.assign_faculty("faculty@strathmore.edu", project_id)
        faculty_data = faculty.get("/api/faculty/dashboard").get_json()
        faculty_project = next(
            item for item in faculty_data["projects"] if item["id"] == project_id
        )
        self.assertEqual(faculty_project["coordinatorName"], "Coordinator")
        self.assertEqual(faculty_project["applicationStats"]["total"], 0)
        self.assertTrue(any(item["id"] == project_id for item in faculty_data["submissions"]))
        for log in (
            {
                "type": "Note",
                "summary": "Confidential discussion with the supervision team only.",
                "private": True,
            },
            {
                "type": "Guidance",
                "summary": "The project is making progress against its approved outcomes.",
                "partnerVisible": True,
            },
        ):
            response = self.post(
                faculty,
                f"/api/faculty/projects/{project_id}/supervision",
                log,
                faculty_csrf,
            )
            self.assertEqual(response.status_code, 201, response.get_json())
        partner_summary = next(
            item for item in partner.get("/api/partner/dashboard").get_json()["projects"]
            if item["id"] == project_id
        )
        self.assertIn(
            "The project is making progress",
            " ".join(item["summary"] for item in partner_summary["progressUpdates"]),
        )
        self.assertNotIn(
            "Confidential discussion",
            " ".join(item["summary"] for item in partner_summary["progressUpdates"]),
        )

        response, student_csrf = self.register()
        self.assertEqual(response.status_code, 201)
        student_csrf = self.verify_and_login(
            self.client,
            "student@strathmore.edu",
            student_csrf,
        )
        with solve_server.app.app_context():
            solve_server.get_db().execute(
                "UPDATE users SET retention_review_at = ? WHERE email = ?",
                ("2099-01-01T00:00:00+00:00", "student@strathmore.edu"),
            )
            solve_server.get_db().commit()
        student_projects = self.client.get("/api/projects").get_json()["projects"]
        student_project = next(item for item in student_projects if item["id"] == project_id)
        self.assertTrue(student_project["acceptsSolutions"])
        motivation = self.application_letter()
        self.assertGreaterEqual(len(motivation.split()), 150)
        self.assertLessEqual(len(motivation.split()), 250)
        response = self.post(
            self.client,
            "/api/applications",
            {
                "projectId": project_id,
                "skills": ["Research", "Design"],
                "motivation": motivation,
            },
            student_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        application_id = response.get_json()["id"]
        proposal = {
            "projectId": project_id,
            "title": "Commute information board",
            "description": "A shared board can list routes, expected fares, and reliable departure times.",
        }
        response = self.post(self.client, "/api/solutions", proposal, student_csrf)
        self.assertEqual(response.status_code, 403)

        response = self.post(
            coordinator,
            f"/api/coordinator/applications/{application_id}/decision",
            {"decision": "Approved"},
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        faculty_project = next(
            item for item in faculty.get("/api/faculty/dashboard").get_json()["projects"]
            if item["id"] == project_id
        )
        self.assertEqual(faculty_project["applicationStats"]["accepted"], 1)
        self.assertEqual(faculty_project["students"][0]["name"], "Test Student")
        self.assertNotIn("email", faculty_project["students"][0])

        response = self.post(self.client, "/api/solutions", proposal, student_csrf)
        self.assertEqual(response.status_code, 201, response.get_json())
        solution_id = response.get_json()["id"]
        with solve_server.app.app_context():
            retention_date = solve_server.get_db().execute(
                "SELECT retention_review_at FROM users WHERE email = ?",
                ("student@strathmore.edu",),
            ).fetchone()["retention_review_at"]
        self.assertIsNone(retention_date)
        response = self.post(self.client, "/api/solutions", proposal, student_csrf)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            self.client.get(f"/api/projects/{project_id}/workspace").status_code,
            200,
        )

        partner_solutions = partner.get("/api/partner/solutions").get_json()["solutions"]
        submitted_solution = next(
            solution for solution in partner_solutions if solution["id"] == solution_id
        )
        self.assertEqual(submitted_solution["submitterName"], "Student submission")
        response = self.post(
            partner,
            f"/api/partner/solutions/{solution_id}/decision",
            {"decision": "Declined"},
            partner_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        my_solutions = self.client.get("/api/solutions").get_json()["solutions"]
        self.assertEqual(my_solutions[0]["status"], "Declined")
        self.assertEqual(self.client.get("/api/partner/solutions").status_code, 403)

        other_partner = solve_server.app.test_client()
        other_csrf = self.csrf_for(other_partner)
        response, other_csrf = self.register(
            email="other-partner@strathmore.edu",
            client=other_partner,
            admissionNumber="PARTNER002",
        )
        self.assertEqual(response.status_code, 201)
        response = self.post(
            other_partner,
            "/api/auth/verify",
            {"token": self.mail_tokens[-1]},
            other_csrf,
        )
        self.assertEqual(response.status_code, 200)
        with solve_server.app.app_context():
            other_user = solve_server.get_db().execute(
                "SELECT id FROM users WHERE email = ?",
                ("other-partner@strathmore.edu",),
            ).fetchone()
            solve_server.get_db().execute(
                "INSERT INTO user_roles (user_id, role) VALUES (?, 'partner')",
                (other_user["id"],),
            )
            solve_server.get_db().commit()
        response = self.post(
            other_partner,
            "/api/auth/login",
            {
                "email": "other-partner@strathmore.edu",
                "password": "a-secure-test-password",
                "role": "partner",
            },
            other_csrf,
        )
        self.assertEqual(response.status_code, 200)
        other_csrf = response.get_json()["csrfToken"]
        self.assertEqual(
            other_partner.get("/api/partner/solutions").get_json()["solutions"],
            [],
        )
        response = self.post(
            other_partner,
            f"/api/partner/solutions/{solution_id}/decision",
            {"decision": "Accepted"},
            other_csrf,
        )
        self.assertEqual(response.status_code, 404)

        completion_note = "We tested the shared commute board with students and documented the route and fare improvements."
        response = self.post(
            self.client,
            f"/api/projects/{project_id}/completion-request",
            {"note": completion_note},
            student_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        faculty_project = next(
            item for item in faculty.get("/api/faculty/dashboard").get_json()["projects"]
            if item["id"] == project_id
        )
        self.assertEqual(faculty_project["projectStatus"], "Review requested")
        self.assertEqual(faculty_project["completionNote"], completion_note)
        response = self.post(
            faculty,
            f"/api/faculty/projects/{project_id}/decision",
            {"decision": "Return to team", "note": "Include the latest user test results."},
            faculty_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        faculty_project = next(
            item for item in faculty.get("/api/faculty/dashboard").get_json()["projects"]
            if item["id"] == project_id
        )
        self.assertEqual(faculty_project["projectStatus"], "Active")
        self.assertEqual(faculty_project["facultyFeedback"], "Include the latest user test results.")

        completion_note = "We added the requested user test results and documented the final route and fare improvements."
        response = self.client.post(
            f"/api/projects/{project_id}/documents",
            data={
                "description": "Approved final report",
                "file": (io.BytesIO(b"%PDF-1.7\nApproved partner deliverable"), "final-report.pdf"),
            },
            content_type="multipart/form-data",
            headers={"X-CSRF-Token": student_csrf},
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        document_id = response.get_json()["id"]
        response = self.post(
            self.client,
            f"/api/projects/{project_id}/deliverables",
            {
                "type": "Research report",
                "title": "Final route and fare report",
                "description": "Documented the tested route and fare improvements and supporting research.",
                "documentId": document_id,
                "final": True,
            },
            student_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        deliverable_id = response.get_json()["id"]
        response = self.post(
            faculty,
            f"/api/faculty/projects/{project_id}/deliverables/{deliverable_id}/decision",
            {"decision": "Request changes", "feedback": "Add the final review findings."},
            faculty_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        response = self.client.patch(
            f"/api/projects/{project_id}/deliverables/{deliverable_id}",
            json={
                "title": "Revised final route and fare report",
                "description": "Documented the final review findings, tested route, and fare improvements.",
                "documentId": document_id,
            },
            headers={"X-CSRF-Token": student_csrf},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        response = self.post(
            self.client,
            f"/api/projects/{project_id}/completion-request",
            {"note": completion_note},
            student_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        response = self.post(
            faculty,
            f"/api/faculty/projects/{project_id}/deliverables/{deliverable_id}/decision",
            {"decision": "Approved"},
            faculty_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        with solve_server.app.app_context():
            history_count = solve_server.get_db().execute(
                "SELECT COUNT(*) FROM project_deliverable_history WHERE deliverable_id = ?",
                (deliverable_id,),
            ).fetchone()[0]
        self.assertEqual(history_count, 4)
        faculty_project = next(
            item for item in faculty.get("/api/faculty/dashboard").get_json()["projects"]
            if item["id"] == project_id
        )
        criteria = faculty_project["evaluationCriteria"]
        response = self.post(
            faculty,
            f"/api/faculty/projects/{project_id}/evaluation",
            {
                "decision": "Approved",
                "feedback": "The project meets its objectives and provides a useful outcome.",
                "scores": {item["id"]: item["maxScore"] for item in criteria},
            },
            faculty_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        self.assertEqual(response.get_json()["handoffStatus"], "Awaiting partner")
        self.assertTrue(
            any(
                item["kind"] == "approved_deliverable_available"
                for item in partner.get("/api/notifications").get_json()["notifications"]
            )
        )
        partner_project = next(
            item for item in partner.get("/api/partner/dashboard").get_json()["projects"]
            if item["id"] == project_id
        )
        self.assertEqual(partner_project["projectStatus"], "Awaiting partner")
        self.assertNotIn("completionNote", partner_project)
        self.assertNotIn("finalEvaluations", partner_project)
        approved_deliverable = next(
            item for item in partner_project["approvedDeliverables"]
            if item["id"] == deliverable_id
        )
        self.assertEqual(approved_deliverable["documentId"], document_id)
        downloaded = partner.get(
            f"/api/partner/projects/{project_id}/deliverables/{deliverable_id}/download"
        )
        self.assertEqual(downloaded.status_code, 200)
        self.assertTrue(downloaded.data.startswith(b"%PDF-"))
        downloaded.close()
        denied_download = other_partner.get(
            f"/api/partner/projects/{project_id}/deliverables/{deliverable_id}/download"
        )
        self.assertEqual(denied_download.status_code, 404)
        response = self.post(
            partner,
            f"/api/partner/projects/{project_id}/feedback",
            {
                "deliverableId": deliverable_id,
                "scores": {
                    "relevance": 5,
                    "usefulness": 4,
                    "clarity": 5,
                    "feasibility": 4,
                    "impact": 5,
                    "satisfaction": 5,
                },
                "comments": "The report is clear and useful for our partner team.",
            },
            partner_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        response = self.post(
            partner,
            f"/api/partner/projects/{project_id}/handoff/acknowledge",
            {"acknowledgement": "We received and reviewed the approved final report."},
            partner_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        partner_project = next(
            item for item in partner.get("/api/projects").get_json()["projects"]
            if item["id"] == project_id
        )
        self.assertEqual(partner_project["projectStatus"], "Completed")
        with solve_server.app.app_context():
            retention_date = solve_server.get_db().execute(
                "SELECT retention_review_at FROM users WHERE email = ?",
                ("student@strathmore.edu",),
            ).fetchone()["retention_review_at"]
        self.assertIsNotNone(retention_date)

    def test_faculty_can_terminate_a_project_but_coordinator_cannot(self):
        coordinator = solve_server.app.test_client()
        coordinator_csrf = self.csrf_for(coordinator)
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            client=coordinator,
            fullName="Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        coordinator_csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )
        project = {
            "shortName": "Safe Routes",
            "title": "Plan safer routes to campus",
            "source": "Campus safety",
            "description": "Help students identify safer routes to campus.",
            "impact": "Improve student safety.",
            "skillsRequired": ["Research"],
            "stage": "Problem discovery",
            "capacity": 4,
        }
        response = self.post(
            coordinator,
            "/api/coordinator/projects",
            project,
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        project_id = response.get_json()["projectId"]

        solve_server.app.config["FACULTY_EMAILS"] = {"faculty@strathmore.edu"}
        faculty = solve_server.app.test_client()
        faculty_csrf = self.csrf_for(faculty)
        response, faculty_csrf = self.register(
            email="faculty@strathmore.edu",
            client=faculty,
            fullName="Faculty Supervisor",
        )
        self.assertEqual(response.status_code, 201)
        faculty_csrf = self.verify_and_login(
            faculty,
            "faculty@strathmore.edu",
            faculty_csrf,
            role="faculty",
        )
        self.assign_faculty("faculty@strathmore.edu", project_id)
        response = self.post(
            coordinator,
            f"/api/faculty/projects/{project_id}/decision",
            {"decision": "Terminated", "note": "The project is out of current scope."},
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 403)

        response = self.post(
            faculty,
            f"/api/faculty/projects/{project_id}/decision",
            {"decision": "Terminated", "note": "The project is out of current scope."},
            faculty_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        supervised = next(
            item for item in faculty.get("/api/faculty/dashboard").get_json()["projects"]
            if item["id"] == project_id
        )
        self.assertEqual(supervised["projectStatus"], "Terminated")
        self.assertEqual(supervised["coordinatorName"], "Coordinator")
        response, student_csrf = self.register()
        self.assertEqual(response.status_code, 201)
        student_csrf = self.verify_and_login(
            self.client,
            "student@strathmore.edu",
            student_csrf,
        )
        response = self.post(
            self.client,
            "/api/applications",
            {
                "projectId": project_id,
                "skills": ["Research"],
                "motivation": self.application_letter(),
            },
            student_csrf,
        )
        self.assertEqual(response.status_code, 409, response.get_json())

    def test_coordinator_assigns_and_removes_project_supervisors(self):
        solve_server.app.config["FACULTY_EMAILS"] = {"faculty@strathmore.edu"}
        coordinator_csrf = self.csrf_for(self.client)
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            client=self.client,
            fullName="Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        coordinator_csrf = self.verify_and_login(
            self.client,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )

        faculty = solve_server.app.test_client()
        faculty_csrf = self.csrf_for(faculty)
        response, faculty_csrf = self.register(
            email="faculty@strathmore.edu",
            client=faculty,
            fullName="Faculty Supervisor",
        )
        self.assertEqual(response.status_code, 201)
        faculty_csrf = self.verify_and_login(
            faculty,
            "faculty@strathmore.edu",
            faculty_csrf,
            role="faculty",
        )
        with solve_server.app.app_context():
            faculty_id = solve_server.get_db().execute(
                "SELECT id FROM users WHERE email = ?",
                ("faculty@strathmore.edu",),
            ).fetchone()["id"]

        self.assertEqual(
            faculty.get("/api/faculty/dashboard").get_json()["projects"],
            [],
        )
        response = self.post(
            self.client,
            "/api/coordinator/projects/farm-market/supervisors",
            {"facultyUserId": faculty_id},
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        self.assertEqual(
            self.post(
                self.client,
                "/api/faculty/projects/farm-market/evaluation",
                {"decision": "Approved"},
                coordinator_csrf,
            ).status_code,
            403,
        )
        self.assertIn(
            "farm-market",
            [
                project["id"]
                for project in faculty.get("/api/faculty/dashboard").get_json()["projects"]
            ],
        )
        self.assertEqual(
            faculty.get("/api/faculty/projects/access-map/supervision").status_code,
            404,
        )
        self.assertTrue(
            any(
                item["kind"] == "faculty_project_assigned"
                for item in faculty.get("/api/notifications").get_json()["notifications"]
            )
        )
        response = self.client.delete(
            f"/api/coordinator/projects/farm-market/supervisors/{faculty_id}",
            headers={"X-CSRF-Token": coordinator_csrf},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(
            faculty.get("/api/faculty/dashboard").get_json()["projects"],
            [],
        )

    def test_student_can_withdraw_pending_application(self):
        response, csrf = self.register()
        self.assertEqual(response.status_code, 201)
        csrf = self.verify_and_login(self.client, "student@strathmore.edu", csrf)

        response = self.post(
            self.client,
            "/api/applications",
            {
                "projectId": "farm-market",
                "skills": ["Research"],
                "motivation": self.application_letter(),
            },
            csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        application_id = response.get_json()["id"]

        response = self.client.delete(
            f"/api/applications/{application_id}",
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        applications = self.client.get("/api/applications").get_json()["applications"]
        self.assertEqual(applications, [])

        response = self.post(
            self.client,
            "/api/applications",
            {
                "projectId": "farm-market",
                "skills": ["Research"],
                "motivation": self.application_letter(),
            },
            csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())

    def test_application_persists_and_workspace_requires_approval(self):
        response, csrf = self.register()
        self.assertEqual(response.status_code, 201)
        csrf = self.verify_and_login(self.client, "student@strathmore.edu", csrf)

        for invalid_motivation in (
            "I want to work with a cross-disciplinary team.",
            " ".join(["research"] * 251),
        ):
            response = self.post(
                self.client,
                "/api/applications",
                {
                    "projectId": "farm-market",
                    "skills": ["Research"],
                    "motivation": invalid_motivation,
                },
                csrf,
            )
            self.assertEqual(response.status_code, 400)

        response = self.post(
            self.client,
            "/api/applications",
            {
                "projectId": "farm-market",
                "skills": ["Research", "Product design"],
                "motivation": self.application_letter(),
            },
            csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        application_id = response.get_json()["id"]

        response = self.client.get("/api/applications")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["applications"][0]["id"], application_id)
        self.assertEqual(response.get_json()["applications"][0]["status"], "Pending")

        response = self.client.get("/api/projects/farm-market/workspace")
        self.assertEqual(response.status_code, 403)

        coordinator = solve_server.app.test_client()
        coordinator_csrf = self.csrf_for(coordinator)
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            client=coordinator,
            fullName="Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        coordinator_csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )
        response = coordinator.get("/api/coordinator/applications")
        self.assertEqual(response.status_code, 200)
        applicant = response.get_json()["applications"][0]
        self.assertEqual(applicant["admissionNumber"], "TEST001")
        self.assertEqual(applicant["email"], "student@strathmore.edu")

        response = self.post(
            coordinator,
            f"/api/coordinator/applications/{application_id}/decision",
            {"decision": "Approved"},
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())

        response = self.client.get("/api/projects/farm-market/workspace")
        self.assertEqual(response.status_code, 200)
        project = response.get_json()["project"]
        self.assertIn("Test Student", [member["name"] for member in project["members"]])
        self.assertEqual(project["progress"], 0)
        self.assertEqual(len(project["milestones"]), 5)
        student_member = next(
            member for member in project["members"] if member["name"] == "Test Student"
        )
        self.assertNotIn("userId", student_member)

        other_student = solve_server.app.test_client()
        other_csrf = self.csrf_for(other_student)
        response, other_csrf = self.register(
            email="other@strathmore.edu",
            client=other_student,
            admissionNumber="TEST002",
        )
        self.assertEqual(response.status_code, 201)
        other_csrf = self.verify_and_login(
            other_student, "other@strathmore.edu", other_csrf
        )
        project = next(
            item
            for item in other_student.get("/api/projects").get_json()["projects"]
            if item["id"] == "farm-market"
        )
        self.assertNotIn("Test Student", [member["name"] for member in project["members"]])
        response = other_student.get("/api/projects/farm-market/workspace")
        self.assertEqual(response.status_code, 403)

        workspace = self.client.get("/api/projects/farm-market/workspace").get_json()["project"]
        first_milestone, second_milestone = workspace["milestones"][:2]
        first_milestone_url = (
            f"/api/projects/farm-market/milestones/{first_milestone['id']}"
        )
        self.assertEqual(
            self.post(
                other_student,
                first_milestone_url + "/status",
                {"status": "In progress"},
                other_csrf,
            ).status_code,
            403,
        )
        response = self.post(
            self.client,
            first_milestone_url + "/status",
            {"status": "Completed"},
            csrf,
        )
        self.assertEqual(response.status_code, 409)
        for status in ("In progress", "Completed"):
            response = self.post(
                self.client,
                first_milestone_url + "/status",
                {"status": status},
                csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())
        response = self.post(
            self.client,
            first_milestone_url + "/review",
            {},
            csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())

        second_milestone_url = (
            f"/api/projects/farm-market/milestones/{second_milestone['id']}"
        )
        for status in ("In progress", "Completed"):
            response = self.post(
                self.client,
                second_milestone_url + "/status",
                {"status": status},
                csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())
        response = self.post(
            self.client,
            second_milestone_url + "/review",
            {},
            csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        workspace = self.client.get("/api/projects/farm-market/workspace").get_json()["project"]
        self.assertEqual(workspace["progress"], 40)
        self.assertEqual(workspace["milestones"][0]["reviewStatus"], "Pending")

        self.assertEqual(
            self.post(
                self.client,
                f"/api/faculty/projects/farm-market/milestones/{first_milestone['id']}/decision",
                {"decision": "Approved"},
                csrf,
            ).status_code,
            403,
        )

        solve_server.app.config["FACULTY_EMAILS"] = {"faculty@strathmore.edu"}
        faculty = solve_server.app.test_client()
        faculty_csrf = self.csrf_for(faculty)
        response, faculty_csrf = self.register(
            email="faculty@strathmore.edu",
            client=faculty,
            fullName="Faculty Supervisor",
        )
        self.assertEqual(response.status_code, 201)
        faculty_csrf = self.verify_and_login(
            faculty,
            "faculty@strathmore.edu",
            faculty_csrf,
            role="faculty",
        )
        self.assign_faculty("faculty@strathmore.edu", "farm-market")
        project = next(
            item for item in faculty.get("/api/faculty/dashboard").get_json()["projects"]
            if item["id"] == "farm-market"
        )
        self.assertEqual(project["progress"], 40)
        self.assertEqual(project["milestones"][0]["reviewStatus"], "Pending")
        for milestone, decision, note in (
            (first_milestone, "Approved", ""),
            (second_milestone, "Request changes", "Add the interview findings."),
        ):
            response = self.post(
                faculty,
                f"/api/faculty/projects/farm-market/milestones/{milestone['id']}/decision",
                {"decision": decision, "note": note},
                faculty_csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())

        workspace = self.client.get("/api/projects/farm-market/workspace").get_json()["project"]
        self.assertEqual(workspace["milestones"][0]["reviewStatus"], "Approved")
        self.assertEqual(workspace["milestones"][1]["reviewStatus"], "Changes requested")
        self.assertEqual(
            workspace["milestones"][1]["reviewNote"],
            "Add the interview findings.",
        )
        response = self.post(
            self.client,
            second_milestone_url + "/status",
            {"status": "In progress"},
            csrf,
        )
        self.assertEqual(response.status_code, 200)
        workspace = self.client.get("/api/projects/farm-market/workspace").get_json()["project"]
        self.assertEqual(workspace["milestones"][1]["reviewStatus"], "None")

    def test_coordinator_routes_reject_student_role_and_csrf(self):
        response, csrf = self.register()
        self.assertEqual(response.status_code, 201)
        self.verify_and_login(self.client, "student@strathmore.edu", csrf)

        response = self.client.get("/api/coordinator/applications")
        self.assertEqual(response.status_code, 403)

        response = self.client.post(
            "/api/applications",
            json={
                "projectId": "farm-market",
                "skills": ["Research"],
                "motivation": "I want to contribute to the research work.",
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_password_reset_revokes_existing_session(self):
        response, csrf = self.register()
        self.assertEqual(response.status_code, 201)
        csrf = self.verify_and_login(self.client, "student@strathmore.edu", csrf)
        reset_tokens = []

        with patch.object(
            solve_server,
            "send_password_reset_email",
            side_effect=lambda _email, token: reset_tokens.append(token),
        ):
            response = self.post(
                self.client,
                "/api/auth/request-password-reset",
                {"email": "student@strathmore.edu"},
                csrf,
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(reset_tokens), 1)

        response = self.post(
            self.client,
            "/api/auth/reset-password",
            {"token": reset_tokens[0], "password": "another-secure-password"},
            csrf,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/me").status_code, 401)

        csrf = self.csrf_for(self.client)
        response = self.post(
            self.client,
            "/api/auth/login",
            {"email": "student@strathmore.edu", "password": "a-secure-test-password"},
            csrf,
        )
        self.assertEqual(response.status_code, 401)
        self.assertIn("solve-test.sqlite3", response.get_json()["error"])
        self.assertIn("not shared across databases", response.get_json()["error"])
        with patch.object(solve_server, "APP_ENV", "production"):
            production_response = self.post(
                self.client,
                "/api/auth/login",
                {"email": "unknown@strathmore.edu", "password": "wrong-password"},
                csrf,
            )
        self.assertEqual(production_response.status_code, 401)
        self.assertEqual(
            production_response.get_json()["error"],
            "Invalid email or password.",
        )
        response = self.post(
            self.client,
            "/api/auth/login",
            {"email": "student@strathmore.edu", "password": "another-secure-password"},
            csrf,
        )
        self.assertEqual(response.status_code, 200)

    def test_project_completion_starts_automatic_retention_cleanup(self):
        response, csrf = self.register()
        self.assertEqual(response.status_code, 201)
        csrf = self.verify_and_login(self.client, "student@strathmore.edu", csrf)
        response = self.post(
            self.client,
            "/api/applications",
            {
                "projectId": "farm-market",
                "skills": ["Research"],
                "motivation": self.application_letter(),
            },
            csrf,
        )
        self.assertEqual(response.status_code, 201)

        coordinator = solve_server.app.test_client()
        coordinator_csrf = self.csrf_for(coordinator)
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            client=coordinator,
            fullName="Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        coordinator_csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )
        pending = coordinator.get("/api/coordinator/applications").get_json()["applications"]
        application_id = next(
            item["id"] for item in pending if item["projectId"] == "farm-market"
        )
        response = self.post(
            coordinator,
            f"/api/coordinator/applications/{application_id}/decision",
            {"decision": "Approved"},
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 200)
        response = self.post(
            self.client,
            "/api/projects/farm-market/deliverables",
            {
                "type": "Research report",
                "title": "Farm market final report",
                "description": "Final research findings and recommendations for local produce collection.",
                "final": True,
            },
            csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        deliverable_id = response.get_json()["id"]
        response = self.post(
            self.client,
            "/api/projects/farm-market/completion-request",
            {"note": "The student team completed user interviews and documented a tested farm ordering workflow."},
            csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())

        solve_server.app.config["FACULTY_EMAILS"] = {"faculty@strathmore.edu"}
        faculty = solve_server.app.test_client()
        faculty_csrf = self.csrf_for(faculty)
        response, faculty_csrf = self.register(
            email="faculty@strathmore.edu",
            client=faculty,
            fullName="Faculty Supervisor",
        )
        self.assertEqual(response.status_code, 201)
        faculty_csrf = self.verify_and_login(
            faculty,
            "faculty@strathmore.edu",
            faculty_csrf,
            role="faculty",
        )
        self.assign_faculty("faculty@strathmore.edu", "farm-market")
        response = self.post(
            faculty,
            f"/api/faculty/projects/farm-market/deliverables/{deliverable_id}/decision",
            {"decision": "Approved"},
            faculty_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        faculty_project = next(
            item for item in faculty.get("/api/faculty/dashboard").get_json()["projects"]
            if item["id"] == "farm-market"
        )
        response = self.post(
            faculty,
            "/api/faculty/projects/farm-market/evaluation",
            {
                "decision": "Approved",
                "feedback": "The project meets its objectives and provides a useful outcome.",
                "scores": {
                    item["id"]: item["maxScore"]
                    for item in faculty_project["evaluationCriteria"]
                },
            },
            faculty_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())

        with solve_server.app.app_context():
            user = solve_server.get_db().execute(
                "SELECT retention_review_at FROM users WHERE email = ?",
                ("student@strathmore.edu",),
            ).fetchone()
            self.assertIsNotNone(user["retention_review_at"])
            solve_server.get_db().execute(
                "UPDATE users SET retention_review_at = ? WHERE email = ?",
                ("2000-01-01T00:00:00+00:00", "student@strathmore.edu"),
            )
            solve_server.get_db().commit()

        response = self.client.get("/api/me")
        self.assertEqual(response.status_code, 401)
        connection = sqlite3.connect(solve_server.app.config["DATABASE"])
        try:
            remaining = connection.execute(
                "SELECT COUNT(*) FROM users WHERE email = ?",
                ("student@strathmore.edu",),
            ).fetchone()[0]
            self.assertEqual(remaining, 0)
        finally:
            connection.close()

    def test_universal_submissions_are_private_until_coordinator_approval(self):
        response, csrf = self.register()
        self.assertEqual(response.status_code, 201)
        csrf = self.verify_and_login(self.client, "student@strathmore.edu", csrf)
        response = self.post(
            self.client,
            "/api/submissions",
            {
                "title": "Community oral history project",
                "category": "Creative and cultural projects",
                "description": "Collect and preserve local community histories with student researchers.",
                "visibility": "University",
            },
            csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        submission_id = response.get_json()["id"]
        self.assertEqual(self.client.get("/api/ideas").get_json()["ideas"], [])
        self.assertEqual(
            self.client.get("/api/coordinator/idea-submissions").status_code,
            403,
        )
        own_submissions = self.client.get("/api/submissions/mine").get_json()["submissions"]
        self.assertEqual(len(own_submissions), 1)
        self.assertEqual(own_submissions[0]["id"], submission_id)
        self.assertEqual(own_submissions[0]["status"], "Submitted")

    def test_coordinator_cannot_review_their_own_submission(self):
        response, csrf = self.register(
            email="coordinator@strathmore.edu",
            fullName="Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        csrf = self.verify_and_login(
            self.client,
            "coordinator@strathmore.edu",
            csrf,
            role="coordinator",
        )
        response = self.post(
            self.client,
            "/api/submissions",
            {
                "title": "Cross-faculty reading group",
                "category": "Academic projects",
                "description": "Create a reading group for students from several faculties.",
            },
            csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        response = self.post(
            self.client,
            f"/api/coordinator/idea-submissions/{response.get_json()['id']}/decision",
            {"decision": "Approved"},
            csrf,
        )
        self.assertEqual(response.status_code, 403)

    def test_idea_wall_interests_bookmarks_and_comments_are_persistent(self):
        response, student_csrf = self.register()
        self.assertEqual(response.status_code, 201)
        student_csrf = self.verify_and_login(
            self.client,
            "student@strathmore.edu",
            student_csrf,
        )
        response = self.post(
            self.client,
            "/api/submissions",
            {
                "title": "Community water study",
                "category": "Research proposals",
                "description": "Study access to clean water and share findings with local groups.",
                "visibility": "University",
            },
            student_csrf,
        )
        self.assertEqual(response.status_code, 201)
        submission_id = response.get_json()["id"]

        coordinator = solve_server.app.test_client()
        coordinator_csrf = self.csrf_for(coordinator)
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            client=coordinator,
            fullName="Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        coordinator_csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )
        response = self.post(
            coordinator,
            f"/api/coordinator/idea-submissions/{submission_id}/decision",
            {"decision": "Approved"},
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 200)

        idea = self.client.get("/api/ideas").get_json()["ideas"][0]
        self.assertEqual(idea["interestCount"], 0)
        self.assertFalse(idea["viewerInterested"])
        self.assertNotIn("submitterEmail", idea)
        response = self.post(
            self.client,
            f"/api/ideas/{submission_id}/interest",
            {},
            student_csrf,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["interested"])
        self.assertEqual(response.get_json()["interestCount"], 1)
        response = self.post(
            self.client,
            f"/api/ideas/{submission_id}/bookmark",
            {},
            student_csrf,
        )
        self.assertTrue(response.get_json()["bookmarked"])
        response = self.post(
            self.client,
            f"/api/ideas/{submission_id}/comments",
            {"body": "I can help with field research."},
            student_csrf,
        )
        self.assertEqual(response.status_code, 201)
        comments = self.client.get(
            f"/api/ideas/{submission_id}/comments"
        ).get_json()["comments"]
        self.assertEqual(comments[0]["body"], "I can help with field research.")
        self.assertEqual(comments[0]["authorName"], "Test Student")

    def test_published_idea_discovery_support_notifications_replies_bookmarks_and_shares(self):
        response, owner_csrf = self.register(
            email="idea-owner@strathmore.edu",
            fullName="Idea Owner",
        )
        self.assertEqual(response.status_code, 201)
        owner_csrf = self.verify_and_login(
            self.client,
            "idea-owner@strathmore.edu",
            owner_csrf,
        )
        submission = {
            "title": "Community water study",
            "category": "Research proposals",
            "discipline": "Environmental science",
            "description": "Study access to clean water and share findings with local groups.",
            "problem": "Neighbourhoods need more reliable water access information.",
            "proposedApproach": "Interview households and map reported access.",
            "expectedOutcomes": "A verified community access report.",
            "skills": ["Research", "Data"],
            "preferredCollaborators": "Field researcher, Data analyst",
            "visibility": "University",
        }
        response = self.post(self.client, "/api/submissions", submission, owner_csrf)
        self.assertEqual(response.status_code, 201, response.get_json())
        submission_id = response.get_json()["id"]

        coordinator = solve_server.app.test_client()
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            client=coordinator,
            fullName="Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        coordinator_csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )
        response = self.post(
            coordinator,
            f"/api/coordinator/idea-submissions/{submission_id}/decision",
            {"decision": "Approved"},
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())

        student = solve_server.app.test_client()
        response, student_csrf = self.register(
            email="discoverer@strathmore.edu",
            client=student,
            fullName="Discovering Student",
        )
        self.assertEqual(response.status_code, 201)
        student_csrf = self.verify_and_login(
            student,
            "discoverer@strathmore.edu",
            student_csrf,
        )
        discovered = student.get(
            "/api/ideas?q=water&category=Research%20proposals&skill=Data&perPage=1"
        )
        self.assertEqual(discovered.status_code, 200, discovered.get_json())
        idea = discovered.get_json()["ideas"][0]
        self.assertEqual(idea["id"], submission_id)
        self.assertEqual(idea["creatorName"], "Idea Owner")
        self.assertEqual(idea["discipline"], "Environmental science")
        self.assertEqual(discovered.get_json()["total"], 1)
        featured = student.get("/api/discovery/featured")
        self.assertEqual(featured.status_code, 200, featured.get_json())
        self.assertTrue(any(
            item["id"] == submission_id
            for item in featured.get_json()["trending"]
        ))

        response = self.post(
            student,
            f"/api/ideas/{submission_id}/interest",
            {},
            student_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertTrue(response.get_json()["interested"])
        owner_notifications = self.client.get("/api/notifications").get_json()["notifications"]
        self.assertTrue(any("is interested in Community water study" in n["message"] for n in owner_notifications))

        response = self.post(
            student,
            f"/api/ideas/{submission_id}/comments",
            {
                "body": "I can support the field interviews.",
                "parentCommentId": None,
            },
            student_csrf,
        )
        self.assertEqual(response.status_code, 201)
        parent_comment_id = response.get_json()["id"]
        response = self.post(
            self.client,
            f"/api/ideas/{submission_id}/comments",
            {
                "body": "Thank you. Please help validate the interview questions.",
                "parentCommentId": parent_comment_id,
            },
            owner_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        comments = student.get(
            f"/api/ideas/{submission_id}/comments"
        ).get_json()["comments"]
        self.assertEqual(comments[1]["parentCommentId"], parent_comment_id)
        self.assertTrue(any(
            "replied to your comment" in notification["message"]
            for notification in student.get("/api/notifications").get_json()["notifications"]
        ))

        for action in ("support", "bookmark"):
            response = self.post(
                student,
                f"/api/opportunities/idea/{submission_id}/{action}",
                {},
                student_csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())
            self.assertTrue(response.get_json()["active"])
        response = self.post(
            student,
            f"/api/opportunities/idea/{submission_id}/share",
            {},
            student_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertIn("opportunityType=idea", response.get_json()["shareUrl"])
        saved = student.get("/api/opportunities?type=idea&bookmarked=1").get_json()
        self.assertEqual([item["id"] for item in saved["opportunities"]], [submission_id])

        with solve_server.app.app_context():
            connection = solve_server.get_db()
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM idea_interests WHERE submission_id = ?",
                    (submission_id,),
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM idea_reactions WHERE submission_id = ?",
                    (submission_id,),
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM opportunity_shares WHERE target_id = ?",
                    (submission_id,),
                ).fetchone()[0],
                1,
            )
            self.assertGreater(
                connection.execute(
                    "SELECT COUNT(*) FROM notifications WHERE user_id = ?",
                    (
                        connection.execute(
                            "SELECT id FROM users WHERE email = ?",
                            ("idea-owner@strathmore.edu",),
                        ).fetchone()["id"],
                    ),
                ).fetchone()[0],
                0,
            )

    def test_project_team_request_requires_approval_and_grants_launchpad_access(self):
        coordinator = solve_server.app.test_client()
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            client=coordinator,
            fullName="Project Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        coordinator_csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )
        deadline = (date.today() + timedelta(days=14)).isoformat()
        response = self.post(
            coordinator,
            "/api/coordinator/projects",
            {
                "shortName": "Water Watch",
                "title": "Map community water access",
                "source": "Community research",
                "description": "Build a community-validated water access map.",
                "impact": "Improve access to reliable water information.",
                "skillsRequired": ["Research", "Data"],
                "rolesAvailable": ["Field researcher"],
                "opportunityType": "Research proposals",
                "problem": "Communities lack verified water access information.",
                "objectives": "Collect and validate local water access data.",
                "expectedOutcomes": "A public, verified resource map.",
                "eligibility": "Strathmore students",
                "durationEstimate": "One semester",
                "resourcesRequired": "Field survey equipment",
                "applicationDeadline": deadline,
                "capacity": 3,
                "stage": "Problem discovery",
            },
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        project_id = response.get_json()["projectId"]

        response, student_csrf = self.register()
        self.assertEqual(response.status_code, 201)
        student_csrf = self.verify_and_login(
            self.client,
            "student@strathmore.edu",
            student_csrf,
        )
        details = self.client.get(f"/api/opportunities/project/{project_id}")
        self.assertEqual(details.status_code, 200, details.get_json())
        opportunity = details.get_json()["opportunity"]
        self.assertEqual(opportunity["applicationDeadline"], deadline)
        self.assertEqual(opportunity["rolesAvailable"], ["Field researcher"])
        featured = self.client.get("/api/discovery/featured")
        self.assertEqual(featured.status_code, 200, featured.get_json())
        self.assertTrue(any(
            item["id"] == project_id
            for item in featured.get_json()["seekingCollaborators"]
        ))

        response = self.post(
            self.client,
            f"/api/projects/{project_id}/collaboration-requests",
            {"message": "I can lead field interviews and validate survey results."},
            student_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        request_id = response.get_json()["id"]
        self.assertEqual(
            self.client.get(f"/api/projects/{project_id}/workspace").status_code,
            403,
        )
        malicious_decision = self.post(
            self.client,
            f"/api/projects/collaboration-requests/{request_id}/decision",
            {"decision": "Accepted"},
            student_csrf,
        )
        self.assertEqual(malicious_decision.status_code, 403)
        request_queue = coordinator.get(
            "/api/projects/collaboration-requests"
        ).get_json()["requests"]
        self.assertTrue(next(item for item in request_queue if item["id"] == request_id)["canReview"])

        decision = self.post(
            coordinator,
            f"/api/projects/collaboration-requests/{request_id}/decision",
            {"decision": "Accepted"},
            coordinator_csrf,
        )
        self.assertEqual(decision.status_code, 200, decision.get_json())
        workspace = self.client.get(f"/api/projects/{project_id}/workspace")
        self.assertEqual(workspace.status_code, 200, workspace.get_json())
        self.assertEqual(workspace.get_json()["project"]["members"][-1]["name"], "Test Student")
        joined_projects = self.client.get("/api/projects").get_json()["projects"]
        joined_project = next(project for project in joined_projects if project["id"] == project_id)
        self.assertTrue(joined_project["viewerIsMember"])
        upcoming = self.client.get(
            "/api/opportunities?type=project&deadline=upcoming"
        ).get_json()["opportunities"]
        self.assertTrue(any(project["id"] == project_id for project in upcoming))
        with solve_server.app.app_context():
            request_row = solve_server.get_db().execute(
                "SELECT status FROM project_collaboration_requests WHERE id = ?",
                (request_id,),
            ).fetchone()
            self.assertEqual(request_row["status"], "Accepted")

    def test_university_submission_can_be_returned_resubmitted_approved_and_converted(self):
        response, csrf = self.register()
        self.assertEqual(response.status_code, 201)
        csrf = self.verify_and_login(self.client, "student@strathmore.edu", csrf)
        submission = {
            "title": "Accessible route research",
            "category": "Research proposals",
            "discipline": "Accessibility",
            "description": "Research how students navigate campus routes and identify access barriers.",
            "expectedOutcomes": "A tested route guide.",
            "skills": ["Research", "Accessibility"],
            "visibility": "University",
        }
        response = self.post(self.client, "/api/submissions", submission, csrf)
        self.assertEqual(response.status_code, 201, response.get_json())
        submission_id = response.get_json()["id"]

        coordinator = solve_server.app.test_client()
        coordinator_csrf = self.csrf_for(coordinator)
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            client=coordinator,
            fullName="Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        coordinator_csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )
        response = self.post(
            coordinator,
            f"/api/coordinator/idea-submissions/{submission_id}/decision",
            {"decision": "Needs information", "note": "Add the target student group."},
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())

        submission["beneficiaries"] = "Students with mobility needs"
        response = self.client.put(
            f"/api/submissions/{submission_id}",
            json=submission,
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        response = self.post(
            coordinator,
            f"/api/coordinator/idea-submissions/{submission_id}/decision",
            {"decision": "Approved"},
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        ideas = self.client.get("/api/ideas").get_json()["ideas"]
        self.assertEqual([idea["id"] for idea in ideas], [submission_id])
        self.assertNotIn("submitterEmail", ideas[0])

        response = self.post(
            coordinator,
            f"/api/coordinator/idea-submissions/{submission_id}/convert",
            {
                "shortName": "Access routes",
                "title": "Campus accessibility route guide",
                "source": "Student research proposal",
                "description": "Develop and test an accessible route guide for campus.",
                "impact": "Help students plan accessible journeys.",
                "skillsRequired": ["Research", "Accessibility"],
                "stage": "Problem discovery",
                "capacity": 4,
            },
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        project_id = response.get_json()["projectId"]
        with solve_server.app.app_context():
            saved = solve_server.get_db().execute(
                "SELECT status, converted_project_id FROM submissions WHERE id = ?",
                (submission_id,),
            ).fetchone()
            self.assertEqual(saved["status"], "Converted")
            self.assertEqual(saved["converted_project_id"], project_id)
        self.assertFalse(
            any(idea["id"] == submission_id for idea in self.client.get("/api/ideas").get_json()["ideas"])
        )

    def test_project_launchpad_workflows_persist_and_enforce_membership(self):
        coordinator = solve_server.app.test_client()
        coordinator_csrf = self.csrf_for(coordinator)
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            client=coordinator,
            fullName="Project Coordinator",
        )
        self.assertEqual(response.status_code, 201)
        coordinator_csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )

        students = [
            (self.client, "student@strathmore.edu", "Student One"),
            (solve_server.app.test_client(), "teammate@strathmore.edu", "Student Two"),
        ]
        student_sessions = []
        for index, (client, email, name) in enumerate(students, start=1):
            csrf = self.csrf_for(client)
            response, csrf = self.register(
                email=email,
                client=client,
                fullName=name,
                admissionNumber=f"TEAM{index:03d}",
            )
            self.assertEqual(response.status_code, 201, response.get_json())
            csrf = self.verify_and_login(client, email, csrf)
            user_id = client.get("/api/me").get_json()["user"]["id"]
            student_sessions.append((client, csrf, user_id))
            response = self.post(
                client,
                "/api/applications",
                {
                    "projectId": "farm-market",
                    "skills": ["Research", "Product design"],
                    "motivation": self.application_letter(),
                },
                csrf,
            )
            self.assertEqual(response.status_code, 201, response.get_json())

        pending = coordinator.get("/api/coordinator/applications").get_json()["applications"]
        for _client, email, _name in students:
            application = next(item for item in pending if item["email"] == email)
            response = self.post(
                coordinator,
                f"/api/coordinator/applications/{application['id']}/decision",
                {"decision": "Approved"},
                coordinator_csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())

        student, student_csrf, student_id = student_sessions[0]
        teammate, teammate_csrf, teammate_id = student_sessions[1]
        launchpad_response = student.get("/api/projects/farm-market/launchpad")
        self.assertEqual(launchpad_response.status_code, 200, launchpad_response.get_json())
        launchpad = launchpad_response.get_json()["launchpad"]
        self.assertEqual(launchpad["project"]["templateKey"], "interdisciplinary")
        self.assertIn(student_id, [member["userId"] for member in launchpad["project"]["members"]])

        response = self.post(
            student,
            "/api/projects/farm-market/tasks",
            {
                "title": "Interview local growers",
                "description": "Conduct and summarize the first interviews.",
                "priority": "High",
                "assigneeUserId": teammate_id,
                "deadline": (date.today() + timedelta(days=3)).isoformat(),
            },
            student_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        task_id = response.get_json()["id"]
        response = teammate.patch(
            f"/api/projects/farm-market/tasks/{task_id}",
            json={"status": "Completed"},
            headers={"X-CSRF-Token": teammate_csrf},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        teammate_portfolio = teammate.get("/api/student/portfolio").get_json()["portfolio"]
        teammate_achievement_ids = {
            achievement["id"] for achievement in teammate_portfolio["achievements"]
        }
        self.assertIn("task_master", teammate_achievement_ids)
        self.assertIn("deadline_champion", teammate_achievement_ids)
        task_contribution = next(
            item for item in teammate_portfolio["contributions"]
            if item["type"] == "task_completion"
        )
        self.assertEqual(task_contribution["verificationStatus"], "Pending")
        teammate_notifications = teammate.get("/api/notifications").get_json()["notifications"]
        task_notification = next(
            item for item in student.get("/api/notifications").get_json()["notifications"]
            if item["kind"] == "task_updated"
        )
        self.assertEqual(task_notification["projectId"], "farm-market")
        achievement_notification = next(
            item for item in teammate_notifications
            if item["kind"] == "achievement_earned"
            and item["resourceId"] == "task_master"
        )
        self.assertEqual(achievement_notification["projectId"], "farm-market")
        response = self.post(
            teammate,
            f"/api/projects/farm-market/tasks/{task_id}/comments",
            {"body": "Interview notes are uploaded."},
            teammate_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())

        response = self.post(
            student,
            "/api/projects/farm-market/discussions",
            {"type": "decision", "title": "Research approach", "body": "Start with grower interviews."},
            student_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        post_id = response.get_json()["id"]
        response = self.post(
            teammate,
            f"/api/projects/farm-market/discussions/{post_id}/replies",
            {"body": "I will prepare the interview guide."},
            teammate_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())

        response = self.post(
            student,
            "/api/projects/farm-market/research",
            {
                "type": "source",
                "title": "Community food systems study",
                "authors": "A. Researcher",
                "year": "2025",
                "url": "https://example.org/research",
                "content": "Relevant findings for interview design.",
                "doi": "10.1000/example",
            },
            student_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())

        response = self.post(
            student,
            "/api/projects/farm-market/ideas",
            {"title": "Weekly produce pickup", "category": "Operations", "description": "Coordinate collection windows."},
            student_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        idea_id = response.get_json()["id"]
        response = self.post(
            teammate,
            f"/api/projects/farm-market/ideas/{idea_id}/vote",
            {},
            teammate_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        response = self.post(
            teammate,
            f"/api/projects/farm-market/ideas/{idea_id}/convert-to-task",
            {},
            teammate_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())

        response = student.put(
            "/api/projects/farm-market/budget",
            json={"currency": "KES", "estimatedAmount": "1000.00"},
            headers={"X-CSRF-Token": student_csrf},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        response = self.post(
            student,
            "/api/projects/farm-market/budget/expenses",
            {
                "category": "Transport",
                "description": "Community interview travel",
                "amount": "250.50",
                "date": date.today().isoformat(),
                "fundingSource": "Student research fund",
            },
            student_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())

        response = self.post(
            student,
            "/api/projects/farm-market/meetings",
            {
                "title": "Weekly project sync",
                "agenda": "Review interview findings.",
                "scheduledAt": (date.today() + timedelta(days=2)).isoformat() + "T15:00:00",
                "attendeeIds": [student_id, teammate_id],
            },
            student_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        meeting_id = response.get_json()["id"]
        response = student.patch(
            f"/api/projects/farm-market/meetings/{meeting_id}",
            json={"minutes": "Agreed on interview locations.", "decisions": "Use a shared guide.",
                  "actionTaskIds": [task_id]},
            headers={"X-CSRF-Token": student_csrf},
        )
        self.assertEqual(response.status_code, 200, response.get_json())

        response = student.post(
            "/api/projects/farm-market/documents",
            data={
                "description": "Interview plan",
                "file": (io.BytesIO(b"%PDF-1.7\nLaunchpad test file"), "interview-plan.pdf"),
            },
            content_type="multipart/form-data",
            headers={"X-CSRF-Token": student_csrf},
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        document_id = response.get_json()["id"]
        downloaded = teammate.get(
            f"/api/projects/farm-market/documents/{document_id}/download"
        )
        self.assertEqual(downloaded.status_code, 200)
        self.assertTrue(downloaded.data.startswith(b"%PDF-"))
        downloaded.close()

        milestone_id = launchpad["project"]["milestones"][0]["id"]
        for status in ("In progress", "Completed"):
            response = self.post(
                student,
                f"/api/projects/farm-market/milestones/{milestone_id}/status",
                {"status": status},
                student_csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())
        response = self.post(
            student,
            f"/api/projects/farm-market/milestones/{milestone_id}/evidence",
            {"evidence": "Completed the research and summarized the interview outcomes.",
             "documentId": document_id},
            student_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        first_evidence_id = response.get_json()["id"]

        guest = solve_server.app.test_client()
        guest_csrf = self.csrf_for(guest)
        response, guest_csrf = self.register(
            email="guest@strathmore.edu",
            client=guest,
            fullName="Unapproved Guest",
            admissionNumber="GUEST001",
        )
        self.assertEqual(response.status_code, 201)
        guest_csrf = self.verify_and_login(guest, "guest@strathmore.edu", guest_csrf)
        denied = guest.get("/api/projects/farm-market/launchpad")
        self.assertEqual(denied.status_code, 403, denied.get_json())
        denied_document = guest.get(
            f"/api/projects/farm-market/documents/{document_id}/download"
        )
        self.assertEqual(denied_document.status_code, 403, denied_document.get_json())
        denied_task = self.post(
            guest,
            "/api/projects/farm-market/tasks",
            {"title": "Unauthorised task"},
            guest_csrf,
        )
        self.assertEqual(denied_task.status_code, 403, denied_task.get_json())

        with patch.dict(
            solve_server.app.config,
            {"FACULTY_EMAILS": {"faculty@strathmore.edu"}},
        ):
            faculty = solve_server.app.test_client()
            faculty_csrf = self.csrf_for(faculty)
            response, faculty_csrf = self.register(
                email="faculty@strathmore.edu",
                client=faculty,
                fullName="Project Supervisor",
                admissionNumber="FAC001",
            )
            self.assertEqual(response.status_code, 201, response.get_json())
            faculty_csrf = self.verify_and_login(
                faculty, "faculty@strathmore.edu", faculty_csrf, role="faculty"
            )
            self.assign_faculty("faculty@strathmore.edu", "farm-market")
            pending_contributions = faculty.get(
                "/api/faculty/projects/farm-market/contributions"
            ).get_json()["contributions"]
            pending_task_contribution = next(
                item for item in pending_contributions
                if item["title"] == "Completed task: Interview local growers"
            )
            response = self.post(
                faculty,
                "/api/faculty/projects/farm-market/contributions/" +
                    pending_task_contribution["id"] + "/decision",
                {"decision": "Verified", "note": "The task completion is supported by project activity."},
                faculty_csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())
            response = self.post(
                faculty,
                "/api/faculty/projects/farm-market/contributions",
                {
                    "studentId": teammate_id,
                    "type": "team_leadership",
                    "title": "Coordinated interview preparation",
                    "summary": "Organised team members and prepared the interview schedule and fieldwork materials.",
                },
                faculty_csrf,
            )
            self.assertEqual(response.status_code, 201, response.get_json())
            teammate_portfolio_after_review = teammate.get(
                "/api/student/portfolio"
            ).get_json()["portfolio"]
            reviewed_task_contribution = next(
                item for item in teammate_portfolio_after_review["contributions"]
                if item["id"] == pending_task_contribution["id"]
            )
            self.assertEqual(reviewed_task_contribution["verificationStatus"], "Verified")
            self.assertIn(
                "team_leader",
                {item["id"] for item in teammate_portfolio_after_review["achievements"]},
            )
            response = self.post(
                faculty,
                f"/api/faculty/projects/farm-market/milestone-evidence/{first_evidence_id}/decision",
                {"decision": "Request changes", "feedback": "Add the interview summary."},
                faculty_csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())
            response = self.post(
                student,
                f"/api/projects/farm-market/milestones/{milestone_id}/evidence",
                {"evidence": "Revised: added the summarized interview findings and supporting document.",
                 "documentId": document_id},
                student_csrf,
            )
            self.assertEqual(response.status_code, 201, response.get_json())
            second_evidence_id = response.get_json()["id"]
            self.assertEqual(response.get_json()["revision"], 2)
            response = self.post(
                faculty,
                f"/api/faculty/projects/farm-market/milestone-evidence/{second_evidence_id}/decision",
                {"decision": "Approved"},
                faculty_csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())

            response = self.post(
                student,
                "/api/projects/farm-market/deliverables",
                {
                    "type": "Research report",
                    "title": "Grower interview report",
                    "description": "The project findings and recommendations for local produce collection.",
                    "documentId": document_id,
                    "final": True,
                },
                student_csrf,
            )
            self.assertEqual(response.status_code, 201, response.get_json())
            deliverable_id = response.get_json()["id"]
            response = self.post(
                faculty,
                f"/api/faculty/projects/farm-market/deliverables/{deliverable_id}/decision",
                {"decision": "Request changes", "feedback": "Include a short executive summary."},
                faculty_csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())
            response = student.patch(
                f"/api/projects/farm-market/deliverables/{deliverable_id}",
                json={
                    "title": "Grower interview report - revised",
                    "description": "The revised project findings include an executive summary and recommendations for local produce collection.",
                    "documentId": document_id,
                },
                headers={"X-CSRF-Token": student_csrf},
            )
            self.assertEqual(response.status_code, 200, response.get_json())
            response = self.post(
                faculty,
                f"/api/faculty/projects/farm-market/deliverables/{deliverable_id}/decision",
                {"decision": "Approved"},
                faculty_csrf,
            )
            self.assertEqual(response.status_code, 200, response.get_json())

        final_launchpad = student.get("/api/projects/farm-market/launchpad").get_json()["launchpad"]
        self.assertTrue(any(task["id"] == task_id and task["status"] == "Completed" for task in final_launchpad["tasks"]))
        self.assertTrue(any(entry["type"] == "source" for entry in final_launchpad["research"]))
        self.assertTrue(any(item["title"] == "Weekly project sync" and item["minutes"] for item in final_launchpad["meetings"]))
        self.assertTrue(any(item["documentId"] == document_id for item in final_launchpad["deliverables"]))
        self.assertEqual(final_launchpad["evidence"][0]["status"], "Approved")
        self.assertTrue(final_launchpad["activity"])

    def test_file_backed_migration_creates_verified_backup_and_is_idempotent(self):
        database_path = Path(self.temp_dir.name) / "legacy.sqlite3"
        solve_server.init_database(database_path)
        with closing(sqlite3.connect(database_path)) as connection:
            original_projects = connection.execute(
                "SELECT COUNT(*) FROM projects"
            ).fetchone()[0]
            connection.execute("DROP TABLE schema_migrations")
            connection.commit()

        solve_server.init_database(database_path)
        backups = list((database_path.parent / "backups").glob("legacy.pre-migration-*.sqlite3"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as backup:
            self.assertEqual(
                backup.execute("PRAGMA integrity_check").fetchone()[0],
                "ok",
            )
            self.assertIsNone(
                backup.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
                ).fetchone()
            )
            self.assertEqual(
                backup.execute("SELECT COUNT(*) FROM projects").fetchone()[0],
                original_projects,
            )
        with closing(sqlite3.connect(database_path)) as migrated:
            versions = migrated.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
            self.assertEqual(versions, [(1,), (2,), (3,), (4,), (5,), (6,)])
            self.assertIsNotNone(
                migrated.execute(
                    "SELECT 1 FROM sqlite_master "
                    "WHERE type='table' AND name='idea_collaboration_requests'"
                ).fetchone()
            )
            for table in (
                "idea_reactions",
                "project_collaboration_requests",
                "opportunity_shares",
                "notifications",
                "project_tasks",
                "project_documents",
                "project_milestone_evidence",
                "project_deliverables",
                "project_templates",
                "project_activity",
                "student_profiles",
                "notification_preferences",
                "notification_email_outbox",
                "achievement_catalog",
                "user_achievements",
                "student_contributions",
                "portfolio_selections",
            ):
                with self.subTest(table=table):
                    self.assertIsNotNone(
                        migrated.execute(
                            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                            (table,),
                        ).fetchone()
                    )
            project_columns = {
                row[1] for row in migrated.execute("PRAGMA table_info(projects)")
            }
            self.assertIn("application_deadline", project_columns)
            self.assertIn("template_key", project_columns)
            self.assertIn("start_date", project_columns)
            self.assertIn("end_date", project_columns)

        solve_server.init_database(database_path)
        self.assertEqual(
            len(list((database_path.parent / "backups").glob("legacy.pre-migration-*.sqlite3"))),
            1,
        )

    def test_launchpad_schema_upgrade_creates_a_verified_pre_migration_backup(self):
        database_path = Path(self.temp_dir.name) / "schema-three.sqlite3"
        solve_server.init_database(database_path)
        with closing(sqlite3.connect(database_path)) as connection:
            original_projects = connection.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
            connection.execute("DELETE FROM schema_migrations WHERE version IN (5, 6)")
            connection.commit()

        solve_server.init_database(database_path)
        backups = list(
            (database_path.parent / "backups").glob("schema-three.pre-migration-*.sqlite3")
        )
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as backup:
            self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(
                backup.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0],
                4,
            )
            self.assertEqual(backup.execute("SELECT COUNT(*) FROM projects").fetchone()[0], original_projects)
        with closing(sqlite3.connect(database_path)) as migrated:
            self.assertEqual(
                migrated.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0],
                6,
            )
            self.assertEqual(migrated.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(migrated.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_student_profile_achievement_privacy_and_notification_preferences(self):
        response, csrf = self.register(
            email="portfolio-owner@strathmore.edu",
            fullName="Portfolio Owner",
            admissionNumber="PORTFOLIO-001",
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        csrf = self.verify_and_login(self.client, "portfolio-owner@strathmore.edu", csrf)

        before = self.client.get("/api/student/portfolio")
        self.assertEqual(before.status_code, 200, before.get_json())
        self.assertFalse(any(
            item["id"] == "first_steps"
            for item in before.get_json()["portfolio"]["achievements"]
        ))

        response = self.client.put(
            "/api/notifications/preferences",
            json={
                "project": True,
                "team": True,
                "academic": True,
                "opportunity": True,
                "achievement": False,
                "email": False,
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 200, response.get_json())

        response = self.client.put(
            "/api/student/profile",
            json={
                "bio": "I am a student interested in applied research and collaboration.",
                "skills": ["Research", "Design"],
                "academicInterests": ["Information systems"],
                "areasOfInterest": ["Community innovation"],
                "languages": ["English"],
                "careerInterests": ["Product development"],
                "preferredCategories": ["Research"],
                "researchInterests": ["Food systems"],
                "collaborationPreferences": ["Interdisciplinary teams"],
                "skillsToDevelop": ["Data visualization"],
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertTrue(response.get_json()["completion"]["complete"])

        portfolio = self.client.get("/api/student/portfolio").get_json()["portfolio"]
        self.assertEqual(
            [item["id"] for item in portfolio["achievements"]].count("first_steps"),
            1,
        )
        notifications = self.client.get("/api/notifications").get_json()["notifications"]
        self.assertFalse(any(item["kind"] == "achievement_earned" for item in notifications))

        response = self.client.put(
            "/api/student/portfolio/settings",
            json={
                "visibility": "Public",
                "projects": [],
                "achievements": ["first_steps"],
                "deliverables": [],
                "recognitionOptOut": True,
                "rotateToken": False,
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        public_url = response.get_json()["publicUrl"]
        token = public_url.rsplit("/", 1)[-1]
        public_response = self.client.get("/api/portfolios/public/" + token)
        self.assertEqual(public_response.status_code, 200, public_response.get_json())
        public_portfolio = public_response.get_json()["portfolio"]
        self.assertEqual(
            [item["id"] for item in public_portfolio["achievements"]],
            ["first_steps"],
        )
        self.assertNotIn("email", public_portfolio["profile"])
        self.assertNotIn("admissionNumber", public_portfolio["profile"])
        self.assertNotIn("recognitionOptOut", public_portfolio)

        pdf_response = self.client.get("/api/portfolios/public/" + token + ".pdf")
        self.assertEqual(pdf_response.status_code, 200)
        self.assertEqual(pdf_response.mimetype, "application/pdf")
        self.assertTrue(pdf_response.data.startswith(b"%PDF-1.4"))

        invalid_selection = self.client.put(
            "/api/student/portfolio/settings",
            json={
                "visibility": "Public",
                "projects": ["not-a-project"],
                "achievements": ["first_steps"],
                "deliverables": [],
                "recognitionOptOut": True,
                "rotateToken": False,
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(invalid_selection.status_code, 400)

        with closing(sqlite3.connect(solve_server.app.config["DATABASE"])) as connection:
            connection.row_factory = sqlite3.Row
            owner = connection.execute(
                "SELECT id FROM users WHERE email = ?",
                ("portfolio-owner@strathmore.edu",),
            ).fetchone()
            connection.execute(
                "INSERT INTO user_roles (user_id, role) VALUES (?, 'partner')",
                (owner["id"],),
            )
            connection.commit()
        owner_id = owner["id"]
        response = self.client.put(
            "/api/student/portfolio/settings",
            json={
                "visibility": "University",
                "projects": [],
                "achievements": ["first_steps"],
                "deliverables": [],
                "recognitionOptOut": True,
                "rotateToken": False,
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertIsNone(response.get_json()["publicUrl"])
        self.assertEqual(
            self.client.get("/api/portfolios/university/" + str(owner_id)).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/api/portfolios/public/" + token).status_code,
            404,
        )
        self.post(self.client, "/api/auth/logout", {}, csrf)
        csrf = self.csrf_for(self.client)
        login = self.post(
            self.client,
            "/api/auth/login",
            {
                "email": "portfolio-owner@strathmore.edu",
                "password": "a-secure-test-password",
                "role": "partner",
            },
            csrf,
        )
        self.assertEqual(login.status_code, 200, login.get_json())
        denied = self.client.get(
            "/api/portfolios/university/" + str(owner_id)
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(
            self.client.get("/api/portfolios/public/" + token).status_code,
            404,
        )

    def test_notification_email_outbox_requires_configuration_and_dispatches(self):
        response, csrf = self.register(
            email="notification-owner@strathmore.edu",
            fullName="Notification Owner",
            admissionNumber="NOTIFY-001",
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        csrf = self.verify_and_login(self.client, "notification-owner@strathmore.edu", csrf)
        preferences = {
            "project": True,
            "team": True,
            "academic": True,
            "opportunity": True,
            "achievement": True,
            "email": True,
        }
        response = self.client.put(
            "/api/notifications/preferences",
            json=preferences,
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 409)

        smtp = MagicMock()
        smtp.__enter__.return_value = smtp
        with patch.dict(solve_server.app.config, {"SMTP_HOST": "smtp.example.test"}):
            with patch.object(solve_server.smtplib, "SMTP", return_value=smtp):
                response = self.client.put(
                    "/api/notifications/preferences",
                    json=preferences,
                    headers={"X-CSRF-Token": csrf},
                )
                self.assertEqual(response.status_code, 200, response.get_json())
                response = self.client.put(
                    "/api/student/profile",
                    json={
                        "bio": "A student profile with an interest in research and collaboration.",
                        "skills": ["Research"],
                        "academicInterests": ["Information systems"],
                        "areasOfInterest": ["Community innovation"],
                        "languages": ["English"],
                        "careerInterests": ["Product development"],
                        "researchInterests": ["Food systems"],
                        "skillsToDevelop": ["Data visualization"],
                    },
                    headers={"X-CSRF-Token": csrf},
                )
                self.assertEqual(response.status_code, 200, response.get_json())
                smtp.send_message.assert_called_once()

        with closing(sqlite3.connect(solve_server.app.config["DATABASE"])) as connection:
            row = connection.execute(
                "SELECT status, attempts FROM notification_email_outbox"
            ).fetchone()
        self.assertEqual(row, ("Sent", 1))

    def test_failed_migration_rolls_back_changes_and_keeps_recovery_backup(self):
        database_path = Path(self.temp_dir.name) / "broken-legacy.sqlite3"
        with closing(sqlite3.connect(database_path)) as connection:
            connection.execute("CREATE TABLE projects (id TEXT PRIMARY KEY)")
            connection.commit()

        with self.assertRaises(sqlite3.OperationalError):
            solve_server.init_database(database_path)

        with closing(sqlite3.connect(database_path)) as connection:
            tables = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
            self.assertEqual(tables, [("projects",)])
            self.assertEqual(
                [row[1] for row in connection.execute("PRAGMA table_info(projects)")],
                ["id"],
            )
        backups = list(
            (database_path.parent / "backups").glob("broken-legacy.pre-migration-*.sqlite3")
        )
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as backup:
            self.assertEqual(
                backup.execute("PRAGMA integrity_check").fetchone()[0],
                "ok",
            )

    def test_universal_submission_to_launchpad_is_file_backed_and_role_visible(self):
        database_path = solve_server.app.config["DATABASE"]

        def database_row(query, parameters=()):
            with closing(sqlite3.connect(database_path)) as connection:
                connection.row_factory = sqlite3.Row
                return connection.execute(query, parameters).fetchone()

        owner = solve_server.app.test_client()
        owner_csrf = self.csrf_for(owner)
        response, owner_csrf = self.register(
            email="workflow-owner@strathmore.edu",
            fullName="E2E TEST Idea Owner",
            admissionNumber="E2E-OWNER-001",
            client=owner,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        owner_csrf = self.verify_and_login(
            owner,
            "workflow-owner@strathmore.edu",
            owner_csrf,
        )
        response = self.post(
            owner,
            "/api/submissions",
            {
                "title": "E2E TEST Campus access guide",
                "category": "Research proposals",
                "description": "E2E TEST research and prototype for accessible campus routes.",
                "visibility": "University",
                "skills": ["Research", "Accessibility"],
            },
            owner_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        submission_id = response.get_json()["id"]
        self.assertEqual(
            database_row(
                "SELECT status FROM submissions WHERE id = ?",
                (submission_id,),
            )["status"],
            "Submitted",
        )

        coordinator = solve_server.app.test_client()
        coordinator_csrf = self.csrf_for(coordinator)
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            fullName="E2E TEST Coordinator",
            admissionNumber="E2E-COORD-001",
            client=coordinator,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        coordinator_csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )
        coordinator_submissions = coordinator.get(
            "/api/coordinator/idea-submissions"
        ).get_json()["submissions"]
        self.assertTrue(any(item["id"] == submission_id for item in coordinator_submissions))
        response = self.post(
            coordinator,
            f"/api/coordinator/idea-submissions/{submission_id}/decision",
            {"decision": "Approved"},
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(
            database_row(
                "SELECT status FROM submissions WHERE id = ?",
                (submission_id,),
            )["status"],
            "Approved",
        )
        self.assertIn(
            submission_id,
            [idea["id"] for idea in owner.get("/api/ideas").get_json()["ideas"]],
        )

        response = self.post(
            coordinator,
            f"/api/coordinator/idea-submissions/{submission_id}/convert",
            {
                "shortName": "E2E Access",
                "title": "E2E TEST Accessible campus routes",
                "source": "E2E TEST student research proposal",
                "description": "Prototype and test a guide for accessible campus routes.",
                "impact": "Help students plan accessible journeys.",
                "skillsRequired": ["Research", "Accessibility"],
                "stage": "Problem discovery",
                "capacity": 4,
            },
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        project_id = response.get_json()["projectId"]
        project_row = database_row(
            "SELECT submission_status, published_at FROM projects WHERE id = ?",
            (project_id,),
        )
        self.assertEqual(project_row["submission_status"], "Published")
        self.assertTrue(project_row["published_at"])
        self.assertEqual(
            database_row(
                "SELECT status, converted_project_id FROM submissions WHERE id = ?",
                (submission_id,),
            )["status"],
            "Converted",
        )

        applicant = solve_server.app.test_client()
        applicant_csrf = self.csrf_for(applicant)
        response, applicant_csrf = self.register(
            email="workflow-applicant@strathmore.edu",
            fullName="E2E TEST Applicant",
            admissionNumber="E2E-APPLICANT-001",
            client=applicant,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        applicant_csrf = self.verify_and_login(
            applicant,
            "workflow-applicant@strathmore.edu",
            applicant_csrf,
        )
        published_ids = [
            project["id"] for project in applicant.get("/api/projects").get_json()["projects"]
        ]
        self.assertIn(project_id, published_ids)
        response = self.post(
            applicant,
            "/api/applications",
            {
                "projectId": project_id,
                "skills": ["Research", "Accessibility"],
                "motivation": self.application_letter(),
            },
            applicant_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        application_id = response.get_json()["id"]
        self.assertEqual(
            database_row(
                "SELECT status FROM applications WHERE id = ?",
                (application_id,),
            )["status"],
            "Pending",
        )
        self.assertTrue(
            any(
                item["id"] == application_id
                for item in coordinator.get("/api/coordinator/applications").get_json()["applications"]
            )
        )

        response = self.post(
            coordinator,
            f"/api/coordinator/applications/{application_id}/decision",
            {"decision": "Approved"},
            coordinator_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(
            database_row(
                "SELECT status FROM applications WHERE id = ?",
                (application_id,),
            )["status"],
            "Approved",
        )
        self.assertEqual(
            database_row(
                "SELECT COUNT(*) AS count FROM project_milestones WHERE project_id = ?",
                (project_id,),
            )["count"],
            len(solve_server.PROJECT_MILESTONE_TITLES),
        )
        self.assertEqual(
            applicant.get(f"/api/projects/{project_id}/workspace").status_code,
            200,
        )
        launchpad = applicant.get(
            f"/api/projects/{project_id}/workspace"
        ).get_json()["project"]
        self.assertEqual(launchpad["title"], "E2E TEST Accessible campus routes")
        self.assertEqual(launchpad["progress"], 0)
        self.assertIn("E2E TEST Applicant", [member["name"] for member in launchpad["members"]])
        self.assertEqual(
            applicant.get("/api/applications").get_json()["applications"][0]["status"],
            "Approved",
        )
        self.assertEqual(
            owner.get("/api/submissions/mine").get_json()["submissions"][0]["status"],
            "Converted",
        )

    def test_idea_wall_popular_sort_and_collaboration_request_lifecycle(self):
        database_path = solve_server.app.config["DATABASE"]

        def database_row(query, parameters=()):
            with closing(sqlite3.connect(database_path)) as connection:
                connection.row_factory = sqlite3.Row
                return connection.execute(query, parameters).fetchone()

        owner = solve_server.app.test_client()
        owner_csrf = self.csrf_for(owner)
        response, owner_csrf = self.register(
            email="idea-owner@strathmore.edu",
            fullName="E2E TEST Idea Owner",
            client=owner,
        )
        self.assertEqual(response.status_code, 201)
        owner_csrf = self.verify_and_login(
            owner,
            "idea-owner@strathmore.edu",
            owner_csrf,
        )
        submission_ids = []
        for title in ("E2E TEST Idea with fewer interests", "E2E TEST Popular idea"):
            response = self.post(
                owner,
                "/api/submissions",
                {
                    "title": title,
                    "category": "Ideas and concepts",
                    "description": "A test concept for collaboration and university discovery.",
                    "visibility": "University",
                },
                owner_csrf,
            )
            self.assertEqual(response.status_code, 201)
            submission_ids.append(response.get_json()["id"])

        coordinator = solve_server.app.test_client()
        coordinator_csrf = self.csrf_for(coordinator)
        response, coordinator_csrf = self.register(
            email="coordinator@strathmore.edu",
            fullName="E2E TEST Coordinator",
            client=coordinator,
        )
        self.assertEqual(response.status_code, 201)
        coordinator_csrf = self.verify_and_login(
            coordinator,
            "coordinator@strathmore.edu",
            coordinator_csrf,
            role="coordinator",
        )
        for submission_id in submission_ids:
            response = self.post(
                coordinator,
                f"/api/coordinator/idea-submissions/{submission_id}/decision",
                {"decision": "Approved"},
                coordinator_csrf,
            )
            self.assertEqual(response.status_code, 200)

        requester = solve_server.app.test_client()
        requester_csrf = self.csrf_for(requester)
        response, requester_csrf = self.register(
            email="idea-requester@strathmore.edu",
            fullName="E2E TEST Collaborator",
            client=requester,
        )
        self.assertEqual(response.status_code, 201)
        requester_csrf = self.verify_and_login(
            requester,
            "idea-requester@strathmore.edu",
            requester_csrf,
        )
        response = self.post(
            requester,
            f"/api/ideas/{submission_ids[1]}/interest",
            {},
            requester_csrf,
        )
        self.assertEqual(response.status_code, 200)
        popular = requester.get("/api/ideas?sort=popular")
        self.assertEqual(popular.status_code, 200)
        self.assertEqual(popular.get_json()["ideas"][0]["id"], submission_ids[1])
        self.assertEqual(requester.get("/api/ideas?sort=unknown").status_code, 400)

        response = self.post(
            requester,
            f"/api/ideas/{submission_ids[1]}/collaboration-requests",
            {"message": "I can help with interviews and accessibility testing."},
            requester_csrf,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        request_id = response.get_json()["id"]
        self.assertEqual(
            database_row(
                "SELECT status FROM idea_collaboration_requests WHERE id = ?",
                (request_id,),
            )["status"],
            "Pending",
        )
        self.assertEqual(
            self.post(
                requester,
                f"/api/ideas/{submission_ids[1]}/collaboration-requests",
                {"message": "I can also contribute to this idea."},
                requester_csrf,
            ).status_code,
            409,
        )
        owner_requests = owner.get(
            "/api/ideas/collaboration-requests"
        ).get_json()["requests"]
        self.assertTrue(any(item["id"] == request_id and item["canReview"] for item in owner_requests))
        requester_requests = requester.get(
            "/api/ideas/collaboration-requests"
        ).get_json()["requests"]
        self.assertTrue(
            any(item["id"] == request_id and not item["canReview"] for item in requester_requests)
        )
        self.assertEqual(
            self.post(
                requester,
                f"/api/ideas/collaboration-requests/{request_id}/decision",
                {"decision": "Accepted"},
                requester_csrf,
            ).status_code,
            403,
        )
        response = self.post(
            owner,
            f"/api/ideas/collaboration-requests/{request_id}/decision",
            {"decision": "Accepted"},
            owner_csrf,
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(
            database_row(
                "SELECT status FROM idea_collaboration_requests WHERE id = ?",
                (request_id,),
            )["status"],
            "Accepted",
        )
        updated_idea = next(
            idea for idea in requester.get("/api/ideas?sort=popular").get_json()["ideas"]
            if idea["id"] == submission_ids[1]
        )
        self.assertEqual(updated_idea["viewerCollaborationStatus"], "Accepted")


if __name__ == "__main__":
    unittest.main()
