from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from mousetube_api.admin_otp import otpauth_uri, secret_of


class Command(BaseCommand):
    help = "Show what to give to an authenticator app for the /admin/ sign-in of an account"

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, username, **options):
        if not settings.ADMIN_OTP_KEY:
            raise CommandError("ADMIN_OTP_KEY is not set: the two-factor is off.")
        user = get_user_model().objects.filter(username=username, is_staff=True).first()
        if not user:
            raise CommandError(f"No staff account named {username}.")
        self.stdout.write(f"Key to type in the app: {secret_of(user)}")
        self.stdout.write(f"Or as an address:       {otpauth_uri(user)}")
