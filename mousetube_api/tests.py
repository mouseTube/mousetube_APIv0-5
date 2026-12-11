from io import BytesIO, StringIO
from pathlib import Path
from time import time
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth.models import User as Account
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from . import admin_otp
from .management.commands import import_usv
from .models import Dataset, File, PageView, Protocol, Software, Strain, Subject, User
from .utils import zenodo_files
from .views import ZIP_PLACES


class _Answer:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        yield b"sound"


@override_settings(SECURE_SSL_REDIRECT=False)
class SecurityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        person = User.objects.create(
            name_user="Doe", email_user="jane@lab.test", address_user="1 secret street"
        )
        strain = Strain.objects.create(name="B6", background="B6")
        subject = Subject.objects.create(name="m1", strain=strain, user=person)
        Protocol.objects.create(name="p", user=person)
        cls.file = File.objects.create(
            name="a.wav",
            subject=subject,
            link="https://zenodo.org/records/1/files/a.wav",
        )
        Software.objects.create(name="soft").users.add(person)
        cls.dataset = Dataset.objects.create(name="set", created_by=person)
        cls.dataset.files.add(cls.file)

    def test_no_personal_data_in_the_public_api(self):
        self.assertEqual(self.client.get("/api/user/").status_code, 404)
        for path in ("file", "subject", "protocol", "dataset"):
            body = self.client.get(f"/api/{path}/").content.decode()
            self.assertNotIn("jane@lab.test", body, path)
            self.assertNotIn("secret street", body, path)
        # the contacts of a software are shown, without their address
        body = self.client.get("/api/software/").content.decode()
        self.assertIn("jane@lab.test", body)
        self.assertNotIn("secret street", body)
        # nor can an e-mail be guessed with the search
        found = self.client.get("/api/file/?search=jane@lab").json()
        self.assertEqual(found["count"], 0)

    def test_file_page_and_filters(self):
        found = self.client.get(f"/api/file/{self.file.pk}/").json()
        self.assertEqual(found["name"], "a.wav")
        self.assertNotIn("email_user", found["subject"]["user"])
        values = self.client.get("/api/file/filters/").json()
        self.assertEqual(values, {"species": ["Mus musculus"], "sex": []})
        for query, count in (("species=Mus musculus", 1), ("sex=male", 0)):
            self.assertEqual(
                self.client.get(f"/api/file/?{query}").json()["count"], count, query
            )

    def test_only_the_pages_of_the_site_are_counted(self):
        def track(path):
            return self.client.post("/api/track-page/", {"path": path}).status_code

        with patch("mousetube_api.views.call_command"):
            for path in (
                "/",
                "/vocalizations",
                "/vocalization/3",
                "/dataset/3",
                "/hardware",
                "/team",
            ):
                self.assertEqual(track(path), 200, path)
            for path in ("</script><script>alert(1)</script>", "/x", "/team/../a"):
                self.assertEqual(track(path), 400, path)

    def test_statistics_do_not_inject_markup(self):
        PageView.objects.create(path="</script><img src=x>", count=1)
        Path("logs").mkdir(exist_ok=True)
        with patch(
            "mousetube_api.management.commands.export_page_view.LOGS_DIR",
            self.settings_dir,
        ):
            call_command("export_page_view", verbosity=0)
            html = Path(self.settings_dir, "latest.html").read_text()
        self.assertNotIn("<img src=x>", html)

    def setUp(self):
        from tempfile import TemporaryDirectory

        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings_dir = folder.name

    def test_dataset_search(self):
        for word, count in (("set", 1), ("a.wav", 1), ("nothing", 0)):
            found = self.client.get(f"/api/dataset/?search={word}").json()
            self.assertEqual(found["count"], count, word)
        self.assertEqual(self.client.get("/api/dataset/?filter=name").status_code, 200)

    def test_admin_sign_in_asks_for_a_code(self):
        # the test value of RFC 6238, in 6 digits
        self.assertEqual(
            admin_otp.totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 59 // 30), "287082"
        )
        user = Account.objects.create_user("a", password="p-w-123456", is_staff=True)

        def sign_in(**extra):
            self.client.logout()
            data = {"username": "a", "password": "p-w-123456", "next": "/admin/"}
            return self.client.post("/admin/login/", data | extra).status_code == 302

        self.assertTrue(sign_in())  # off without a key
        with override_settings(ADMIN_OTP_KEY="test-key"):
            code = admin_otp.totp(admin_otp.secret_of(user), int(time() // 30))
            self.client.logout()
            self.assertContains(self.client.get("/admin/login/"), 'name="otp"')
            self.assertFalse(sign_in())
            self.assertTrue(sign_in(otp=code))
            self.assertFalse(sign_in(otp=code))  # used once
            for _ in range(admin_otp.MAX_FAILURES):
                sign_in(otp="000000")
            later = admin_otp.totp(admin_otp.secret_of(user), int(time() // 30) + 1)
            self.assertFalse(sign_in(otp=later))  # locked

    def test_zip_is_for_the_admin_session_only(self):
        url = f"/api/dataset/{self.dataset.pk}/download/?scope=sound"
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertFalse(self.client.get("/api/staff/").json()["staff"])
        self.client.force_login(Account.objects.create(username="u"))
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(Account.objects.create(username="s", is_staff=True))
        self.assertTrue(self.client.get("/api/staff/").json()["staff"])
        with patch.object(zenodo_files.requests, "get", return_value=_Answer()):
            for _ in range(3):  # the place is given back each time
                response = self.client.get(url)
                data = b"".join(response.streaming_content)
                self.assertEqual(ZipFile(BytesIO(data)).read("a.wav"), b"sound")
        self.assertEqual(ZIP_PLACES._value, 2)

    def test_usv_detections_are_read_from_the_zenodo_record(self):
        table = b"#,start,end,duration,maxfreq,maxamp,meanfreq,cvfreq\n1,1.0,1.05,50,70000,-60,68000,0.1\n"
        content = {
            "a_usvseg.csv": table,
            "a_parameters_analysis.csv": b"USVSeg 09r2;gap 30",
        }
        entries = [{"name": n, "size": len(d), "url": n} for n, d in content.items()]

        class Got:
            def __init__(self, url, **kwargs):
                self.content = content[url]

            def raise_for_status(self):
                pass

        with (
            override_settings(MEDIA_ROOT=self.settings_dir),
            patch.object(import_usv, "record_files", return_value=entries),
            patch.object(import_usv.requests, "get", Got),
            patch.object(import_usv.time, "sleep"),
        ):
            call_command("import_usv", stdout=StringIO())
            url = f"/api/file/{self.file.pk}/"
            [found] = self.client.get(url).json()["usv_detections"]
            self.assertEqual((found["tool"], found["summary"]["calls"]), ("usvseg", 1))
            self.assertNotIn("calls", found)
            calls = self.client.get(f"{url}usv/usvseg/").json()["calls"]
            self.assertEqual(calls[0]["start_s"], 1.0)
            for tool in ("ratrec", "unknown"):
                self.assertEqual(self.client.get(f"{url}usv/{tool}/").status_code, 404)
            # a table that cannot be read is said, and does not stop the command
            content["a_usvseg.csv"] = b"nothing"
            with self.assertRaises(CommandError):
                call_command("import_usv", stdout=StringIO(), stderr=StringIO())
