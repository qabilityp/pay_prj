import uuid
from decimal import Decimal
import time
from api.engines import InflationEngine

import pytest
from django.urls import reverse
from api.models import Category, Session, Participant, ParticipantLink, Order

@pytest.mark.django_db
@pytest.mark.parametrize("order_status,expected_status", [
    ("approved", "paid"),
    ("declined", "failed"),
])
def test_fondy_callback(client, order_status, expected_status):
    # 1. Создаем Category
    category = Category.objects.create(slug="test-category")

    # 2. Создаем Session
    session = Session.objects.create(category=category, lang="en")

    # 3. Создаем Participant
    participant = Participant.objects.create(
        session=session,
        name="Test User",
        share_percent=0,
        payment_method="card",
        card_masked="",
        amount_due=100
    )

    # 4. Создаем ParticipantLink
    participant_link = ParticipantLink.objects.create(
        session=session,
        participant=participant,
        status=ParticipantLink.PaymentStatus.PENDING
    )

    # 5. Создаем Order
    order = Order.objects.create(
        amount=100,
        description="Test payment",
        status="pending",
        participant_link=participant_link,
        fondy_order_id=str(uuid.uuid4())
    )

    # 6. Формируем callback данные Fondy
    data = {
        "order_id": order.fondy_order_id,
        "order_status": order_status,
        "amount": 10000,  # например в копейках/центах
    }

    # 7. Вызываем callback эндпоинт
    url = reverse('fondy_callback')  # укажи свой путь
    response = client.post(url, data)

    # 8. Проверяем статус Order и ParticipantLink
    order.refresh_from_db()
    participant_link.refresh_from_db()

    if order_status == "approved":
        assert order.status == "paid"
        assert participant_link.status == ParticipantLink.PaymentStatus.PAID
    else:
        assert order.status == "failed"
        assert participant_link.status == ParticipantLink.PaymentStatus.DECLINED


@pytest.mark.django_db
def test_fondy_decline(client):
    category = Category.objects.create(slug="test-category")

    session = Session.objects.create(category_id=1)
    participant = Participant.objects.create(
        session=session,
        name="Test User",
        share_percent=0,
        payment_method="card",
        amount_due=14.00,
    )
    link = ParticipantLink.objects.create(session=session, participant=participant)
    order_fondy_id = f"{link.token}_{int(time.time())}"
    order = Order.objects.create(
        amount=Decimal("14.00"),
        description="Test payment UAH",
        status="pending",
        participant_link=link,
        fondy_order_id=order_fondy_id
    )

    data = {
        "order_id": order_fondy_id,
        "order_status": "declined"
    }

    response = client.post(reverse("fondy_callback"), data)
    order.refresh_from_db()
    link.refresh_from_db()

    assert response.status_code == 200
    assert order.status == "failed"
    assert link.status == "declined"

@pytest.mark.django_db
def test_split_payment(client):
    category = Category.objects.create(slug="test-category")
    session = Session.objects.create(category=category, lang="en")

    # Создаём участников
    participants = []
    links = []
    orders = []
    for name, amount in [("Alice", 100), ("Bob", 150), ("Charlie", 200)]:
        p = Participant.objects.create(
            session=session,
            name=name,
            share_percent=0,
            payment_method="card",
            amount_due=amount
        )
        participants.append(p)

        link = ParticipantLink.objects.create(
            session=session,
            participant=p,
            status=ParticipantLink.PaymentStatus.PENDING
        )
        links.append(link)

        order = Order.objects.create(
            amount=Decimal(amount),
            description=f"Payment for {name}",
            status="pending",
            participant_link=link,
            fondy_order_id=str(uuid.uuid4())
        )
        orders.append(order)

    # Имитируем callback от Fondy для каждого участника
    for order, link in zip(orders, links):
        data = {"order_id": order.fondy_order_id, "order_status": "approved"}
        response = client.post(reverse("fondy_callback"), data)
        order.refresh_from_db()
        link.refresh_from_db()
        assert response.status_code == 200
        assert order.status == "paid"
        assert link.status == ParticipantLink.PaymentStatus.PAID


