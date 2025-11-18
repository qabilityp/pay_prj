import time

import django
from decimal import Decimal
import sys
import os
from django.test import Client

from django.urls import reverse

# Укажем настройки проекта

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "frendlypay_project.settings")
django.setup()

from api.models import Participant, Session, ParticipantLink, Order

# Создаём сессию (или берём существующую)
session = Session.objects.create(category_id=2)

# Создаём участника
participant = Participant.objects.create(
    session=session,
    name="Test User",
    share_percent=0,
    payment_method="card",
    amount_due=10.00
)

# Создаём ссылку на оплату
link = ParticipantLink.objects.create(
    session=session,
    participant=participant,
    status=ParticipantLink.PaymentStatus.PENDING
)

# Создаём заказ
order_fondy_id = f"{link.token}_{int(time.time())}"
order = Order.objects.create(
    amount=Decimal("10.00"),
    description="Test payment",
    status="pending",
    participant_link=link,
    fondy_order_id=order_fondy_id
)

print("До callback:", link.status, order.status)

client = Client()

data = {
    "order_id": order.fondy_order_id,
    "order_status": "declined"
}

response = client.post("/payment/fondy-callback/", data)  # или reverse("fondy-callback")

link.refresh_from_db()
order.refresh_from_db()

print("После callback:", link.status, order.status)
print("HTTP response:", response.status_code)



# Имитация callback Fondy с отказом
def test_fondy_decline(client):
    # подготовка объектов
    session = Session.objects.create(category_id=1)
    participant = Participant.objects.create(
        session=session,
        name="Test User",
        share_percent=0,
        payment_method="card",
        amount_due=10.00
    )
    link = ParticipantLink.objects.create(session=session, participant=participant)
    order = Order.objects.create(amount=10, description="Test", status="pending", participant_link=link)

    # имитируем данные от Fondy при отказе
    data = {
        "order_id": f"{link.token}_{int(time.time())}",
        "order_status": "declined"
    }

    # вызываем реальный view
    response = client.post(reverse("fondy-callback"), data)

    # обновляем объекты из базы
    link.refresh_from_db()
    order.refresh_from_db()

    assert response.status_code == 200
    assert order.status == "failed"
    assert link.status == "declined"


def test_UAH_decline(client):
    # подготовка объектов
    session = Session.objects.create(category_id=1)
    participant = Participant.objects.create(
        session=session,
        name="Test User",
        share_percent=0,
        payment_method="card",
        amount_due=14.00,
        currency="UAH",
    )
    link = ParticipantLink.objects.create(session=session, participant=participant)
    order_fondy_id = f"{link.token}_{int(time.time())}"
    order = Order.objects.create(
        amount=Decimal("20.00"),
        description="Test payment",
        status="pending",
        participant_link=link,
        fondy_order_id=order_fondy_id
    )

    # имитируем данные от Fondy при отказе
    data = {
        "order_id": f"{link.token}_{int(time.time())}",
        "order_status": "declined"
    }

    # вызываем реальный view
    response = client.post(reverse("fondy-callback"), data)

    # обновляем объекты из базы
    link.refresh_from_db()
    order.refresh_from_db()

    assert response.status_code == 200
    assert order.status == "failed"
    assert link.status == "declined"
