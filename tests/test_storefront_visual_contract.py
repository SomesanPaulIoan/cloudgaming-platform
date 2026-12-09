import os
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent.parent


class StorefrontVisualContractTests(unittest.TestCase):
    def test_homepage_keeps_commercial_contract_and_qualified_catalog_fallback(self):
        os.environ.setdefault("APP_ORIGIN", "http://127.0.0.1:8873")
        with (
            patch("app.db", side_effect=KeyError("visual contract fixture")),
            patch("app.application_open", return_value=False),
            patch("app.bookings_enabled", return_value=False),
            patch("app.mail_enabled", return_value=False),
            patch("app.accepts_orders", return_value=False),
            patch("app.google_accounts.enabled", return_value=False),
        ):
            from app import app

            response = app.test_client().get("/")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Gaming ultra-performant.", html)
        self.assertIn("Direct în browser.", html)
        self.assertIn("NVIDIA GeForce RTX 5080, RTX 4090 și RTX 4080", html)
        self.assertIn("streaming de până la 1440p și 60 FPS", html)
        self.assertNotIn("Nu ai nevoie de un PC de gaming.", html)
        self.assertNotIn("Desktopul rămâne acasă.", html)
        self.assertNotIn("Următoarea tonă de joc", html)
        self.assertIn("Începe gratuit", html)
        self.assertIn("Explorează jocurile", html)
        self.assertIn("Ce jucăm astăzi?", html)
        self.assertIn("Descoperă următoarea ta aventură.", html)
        self.assertIn("Prima oră de gaming este din partea noastră", html)
        self.assertIn('data-founder-offer', html)
        self.assertIn("10 ore de gaming", html)
        self.assertIn("Founding Member", html)
        self.assertNotIn("Catalogul se actualizează", html)
        self.assertNotIn("Publicăm doar jocurile care sunt gata", html)
        self.assertNotIn(">pilot<", html.lower())
        self.assertNotIn("perioada beta", html.lower())
        self.assertIn("/static/home-2027.min.css", html)

    def test_public_catalog_lists_only_backend_authorized_games(self):
        template = (ROOT / "templates/landing.html").read_text()
        self.assertIn("{% if games %}", template)
        self.assertIn("{% for game in free_games[:6] %}", template)
        self.assertIn("{% for game in licensed_games[:6] %}", template)
        self.assertIn("free_games = games | selectattr('free_to_play')", template)
        self.assertIn("licensed_games = games | rejectattr('free_to_play')", template)
        self.assertIn("Fără licență suplimentară", template)
        self.assertIn("Cu licența ta personală", template)
        self.assertNotIn("PUBLIC_GAMES", template)

    def test_auth_preserves_registration_fields_and_brand_image(self):
        template = (ROOT / "templates/landing-account.html").read_text()
        for field in (
            'name="email"',
            'name="phone_national"',
            'name="password"',
            'name="password_confirmation"',
            'name="terms"',
        ):
            with self.subTest(field=field):
                self.assertIn(field, template)
        self.assertIn("/static/art/volcanic/browser.webp", template)
        self.assertIn("Gaming ultra-performant.", template)
        self.assertIn("Direct în browser.", template)
        self.assertIn("feedback", template)
        self.assertIn("cg-core-2027.min.css", template)

    def test_brand_assets_use_the_black_green_palette_without_legacy_purple(self):
        css = "\n".join(
            (ROOT / "static" / name).read_text()
            for name in (
                "storefront.css",
                "brand-2027.css",
                "landing-2027.css",
                "dashboard-2027.css",
                "workspace.css",
                "pricing.css",
            )
        ).lower()
        for color in ("#080808", "#111111", "#76b900", "#a3ff12", "#f5f5f5"):
            with self.subTest(color=color):
                self.assertIn(color, css)
        for legacy in (
            "#795bff",
            "#6748e8",
            "#856fff",
            "#a99aff",
            "rgba(121,91,255",
            "rgba(169,154,255",
        ):
            with self.subTest(legacy=legacy):
                self.assertNotIn(legacy, css)

    def test_homepage_does_not_publish_unvalidated_latency_claims(self):
        template = (ROOT / "templates/landing.html").read_text().lower()
        self.assertNotIn("60 ms", template)
        self.assertNotIn("60ms", template)
        self.assertIn("benchmark-uri dinamice", template)
        self.assertIn("experiența poate varia", template)
        self.assertNotIn("latență de 60", template)


if __name__ == "__main__":
    unittest.main()
