from celery import shared_task
from django.core.cache import cache
from django.core.mail import send_mail
from django.contrib.auth import get_user_model
import datetime

from api.models import Participant

User = get_user_model()

@shared_task
def send_email_reminders():
    participants = Participant.objects.filter(email__isnull=False).exclude(email="")

    for user in participants:
        send_mail(
            'Welcome!',
            'Thanks for joining our service.',
            'noreply@yourapp.com',
            [user.email],
        )

@shared_task
def log_reminder_sent():
    print("✅ Напоминание отправлено:", datetime.datetime.now())

@shared_task
def limited_sender():
    count = cache.get("task_runs", 0)

    if count >= 3:
        return

    print("✅ Напоминание отправлено:", datetime.datetime.now())
    cache.set("task_runs", count + 1)
