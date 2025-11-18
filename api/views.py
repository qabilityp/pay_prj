import json
import logging
import uuid
from django.urls import reverse

import requests
import time

from django.views.decorators.csrf import csrf_exempt
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.decorators import api_view
from django.shortcuts import get_object_or_404, redirect, render

from rest_framework.permissions import AllowAny
from rest_framework import status as http_status

from .models import Category, Session, Participant, ParticipantLink, Order
from .serializers import CategorySerializer, SessionSerializer, ParticipantSerializer, ParticipantLinkSerializer
from .engines import ENGINES, ComputeError, InflationEngine

from django.db.models.signals import post_save
from django.dispatch import receiver

import hashlib
from django.http import HttpResponse, JsonResponse, HttpResponseRedirect
from django.conf import settings

# Категории (для модалки)
class CategoryListView(APIView):
    def get(self, request):
        qs = Category.objects.filter(is_active=True).order_by('id')
        return Response(CategorySerializer(qs, many=True, context={'request': request}).data)

# Сессии
class SessionCreateView(APIView):
    def post(self, request):
        ser = SessionSerializer(data=request.data)
        if not ser.is_valid():
            return Response(ser.errors, status=400)
        category = ser.validated_data['category']  # объект Category
        obj = Session.objects.create(category=category, lang=ser.validated_data.get('lang','en'))
        return Response(SessionSerializer(obj).data, status=201)

class SessionDetailUpdateView(APIView):
    def get(self, request, pk):
        obj = get_object_or_404(Session, pk=pk)
        return Response(SessionSerializer(obj).data)

    def patch(self, request, pk):
        obj = get_object_or_404(Session, pk=pk)
        data = request.data or {}
        if 'data' in data:
            obj.data = data['data']
        if 'lang' in data:
            obj.lang = data['lang']
        obj.save()
        return Response(SessionSerializer(obj).data)

# Участники
class ParticipantListCreateView(APIView):
    def get(self, request, session_id):
        sess = get_object_or_404(Session, pk=session_id)
        return Response(ParticipantSerializer(sess.participants.all(), many=True).data)

    def post(self, request, session_id):
        sess = get_object_or_404(Session, pk=session_id)
        ser = ParticipantSerializer(data=request.data)
        if ser.is_valid():
            p = Participant.objects.create(session=sess, **ser.validated_data)
            return Response(ParticipantSerializer(p).data, status=201)
        return Response(ser.errors, status=400)

class ParticipantDetailView(APIView):
    def patch(self, request, session_id, pk):
        p = get_object_or_404(Participant, pk=pk, session_id=session_id)
        ser = ParticipantSerializer(instance=p, data=request.data, partial=True)
        if ser.is_valid():
            for f, v in ser.validated_data.items():
                setattr(p, f, v)
            p.save()
            return Response(ParticipantSerializer(p).data)
        return Response(ser.errors, status=400)

    def delete(self, request, session_id, pk):
        p = get_object_or_404(Participant, pk=pk, session_id=session_id)
        p.delete()
        return Response(status=204)

# Расчёт
@api_view(['POST'])
def session_compute(request, pk):
    sess = get_object_or_404(Session, pk=pk)
    engine_cls = ENGINES.get(sess.category.engine)
    if not engine_cls:
        return Response({"detail": "Engine not implemented"}, status=400)

    try:
        # считаем
        result = engine_cls.compute(sess, list(sess.participants.all()))
        # сохраняем summary в session.result
        sess.result = result
        sess.save(update_fields=['result'])

        # раскидываем суммы на участников
        per = result.get('per_participant', {})
        # лучше один раз выбрать QuerySet и потом обновлять
        ps = list(sess.participants.all())
        for p in ps:
            p.amount_due = float(per.get(str(p.id), 0))
            p.save(update_fields=['amount_due'])

        response_data = {"result": sess.result}

        if sess.category.use_participants:
            response_data["participants"] = ParticipantSerializer(ps, many=True).data

        # отдаём то, что ждёт фронт
        return Response(response_data)

    except ComputeError as e:
        return Response({"detail": str(e)}, status=400)


# Ссылки
@api_view(['POST'])
def session_generate_links(request, pk):
    sess = get_object_or_404(Session, pk=pk)
    for p in sess.participants.all():
        ParticipantLink.objects.get_or_create(session=sess, participant=p)
    links = ParticipantLink.objects.filter(session=sess)
    return Response(ParticipantLinkSerializer(links, many=True).data)

class ParticipantLinkView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, token):
        link = get_object_or_404(ParticipantLink, token=token)
        data = {
            'participant': ParticipantSerializer(link.participant).data,
            'session': SessionSerializer(link.session).data,
            'status': link.status,
        }
        return Response(data)

    def patch(self, request, token):
        link = get_object_or_404(ParticipantLink, token=token)
        new_status = (request.data or {}).get('status')
        if new_status not in ('pending', 'paid', 'declined'):
            return Response({'detail': 'bad status'}, status=400)
        link.status = new_status
        link.save(update_fields=['status'])
        # вернём короткий объект (как в списке ссылок)
        return Response({'token': str(link.token),
                         'participant': link.participant_id,
                         'status': link.status}, status=http_status.HTTP_200_OK)


#расчет реальной зарплаты под процентами инфляций
@api_view(['POST'])
def statistic_inflation(request):
    #валидация - есть страна или нет , правильный формат даты и суммы
    try:
        country = request.data.get("country")
        if not country:
            return Response({"error": "country is required"}, status=400)

        salary_raw = request.data.get("salary") or request.data.get("salary_amount")
        salary = float(salary_raw)

        year_start = int(request.data.get("year_start"))
        year_end = int(request.data.get("year_end"))
    except Exception:
        return Response({"error": "Invalid input format"}, status=400)

    #разрешенные страны то есть которые скачаны в csv файле
    allowed_countries = ["Ukraine", "Poland", "Germany", "France", "Spain", "Italy"]
    if country not in allowed_countries:
        return Response({"error": f"Unsupported country '{country}'"}, status=400)

    try:
        df_long = InflationEngine.load_inflation_data()
        adjusted_salary = InflationEngine.calculate_real_salary(
            df_long,
            country,
            salary,
            year_start,
            year_end
        )
    except ValueError as e:
        return Response({"error": str(e)}, status=400)

    # 4. Ответ
    response_data = {
        "country": country,
        "currency": request.data.get("currency", ""),
        "year_start": year_start,
        "year_end": year_end,
        "total_cost": round(adjusted_salary, 2),
        "inflation_rate": None  # добавить расчёт средней инфляции
    }

    return Response(response_data)


#общий статус оплаты
@receiver(post_save, sender=ParticipantLink)
def update_session_payment_status(sender, instance, **kwargs):
    session = instance.session

    # Получаем всех участников
    links = session.links.all()
    total = links.count()
    paid = links.filter(status='paid').count()
    declined = links.filter(status='declined').count()

    # Логика определения общего статуса
    if paid == total and total > 0:
        session.payment_status = 'paid'
        session.is_active = True  # все оплатили — активна
    elif paid > 0 and paid < total:
        session.payment_status = 'partial'
        session.is_active = False  # еще не все оплатили
    elif declined == total:
        session.payment_status = 'cancelled'
        session.is_active = False
    else:
        session.payment_status = 'pending'
        session.is_active = False

    session.save(update_fields=['payment_status', 'is_active'])

#статус оплаты каждого участника на странице оплаты
@api_view(['GET'])
def session_detail(request, session_id):
    session = get_object_or_404(Session, pk=session_id)
    data = {
        "id": session.id,
        "payment_status": session.payment_status,
        "participants": ParticipantSerializer(session.participants.all(), many=True).data
    }
    return Response(data)


logger = logging.getLogger(__name__)

# Маппинг статусов Fondy
FONDY_STATUS_MAPPING = {
    'approved': 'paid',
    'declined': 'failed',
    'processing': 'pending',
    'expired': 'failed',
    'reversed': 'failed',
    'voided': 'failed',
}


@csrf_exempt
def create_fondy_payment(request):
    """
    Отправляем данные через API Fondy,
    получаем checkout_url и делаем редирект
    """
    if request.method != 'POST':
        return HttpResponse("Method not allowed", status=405)

    data = request.POST
    logger.info("Received POST data for payment: %s", data)

    merchant_id = int(settings.FONDY_MERCHANT_ID)
    secret_key = settings.FONDY_SECRET_KEY

    order_reference = data.get("orderReference")
    if not order_reference:
        return HttpResponse("<h1>Ошибка</h1><p>orderReference не передан</p>", status=400)


    # Находим participant_link
    try:
        try:
            uuid_value = uuid.UUID(order_reference)
            participant_link = ParticipantLink.objects.get(token=uuid_value)
        except (ValueError, ParticipantLink.DoesNotExist):
            participant_id = int(order_reference)
            participant = Participant.objects.get(id=participant_id)
            participant_link = participant.link
    except (ValueError, Participant.DoesNotExist, ParticipantLink.DoesNotExist):
        return HttpResponse("<h1>Ошибка</h1><p>Участник не найден</p>", status=404)

    # Извлекаем token (participant_link.token)
    link_token = str(participant_link.token)# UUID

    amount = float(data["amount"])
    currency = str(data["currency"])
    description = str(data["description"])

    # Создаем уникальный order_id
    timestamp = int(time.time())
    unique_order_id = f"{link_token}_{timestamp}"

    # Создаем заказ и привязываем к ссылке
    order = Order.objects.create(
        amount=amount,
        description=description,
        status='pending',
        participant_link=participant_link,
        fondy_order_id=unique_order_id
    )

    #ngrok для локальной проверки
    base_url = 'https://2beee4665355.ngrok-free.app'

    request_data = {
        "merchant_id": merchant_id,
        "order_id": unique_order_id,
        "order_desc": description,
        "amount": int(amount * 100),
        "currency": currency,
        "response_url": f"{base_url}/payment/success/?token={link_token}",
        "server_callback_url": f"{base_url}/payment/fondy-callback/",

        # Вернуть если прод:
        # #"response_url": request.build_absolute_uri(f'/payment/success/?token={link_token}'),
        # #"server_callback_url": request.build_absolute_uri('/payment/fondy-callback/'), }
    }

    signature_string = secret_key + '|' + '|'.join(str(request_data[k]) for k in sorted(request_data.keys()))
    signature = hashlib.sha1(signature_string.encode('utf-8')).hexdigest()
    request_data['signature'] = signature

    logger.debug("Signature string: %s", signature_string)
    logger.debug("Signature: %s", signature)

    # Отправляем запрос в Fondy API
    try:
        api_url = "https://api.fondy.eu/api/checkout/url/"
        payload = {"request": request_data}

        response = requests.post(api_url, json=payload, timeout=10)
        response_data = response.json()

        logger.info("Fondy API response: %s", response_data)

        if response_data.get('response', {}).get('response_status') == 'success':
            checkout_url = response_data['response']['checkout_url']
            logger.info("Redirecting to: %s", checkout_url)
            return HttpResponseRedirect(checkout_url)
        else:
            error_message = response_data.get('response', {}).get('error_message', 'Unknown error')
            logger.error("Fondy API error: %s", error_message)
            return HttpResponse(f"<h1>Ошибка оплаты</h1><p>{error_message}</p>", status=400)

    except requests.exceptions.RequestException as e:
        logger.exception("Request to Fondy API failed")
        return HttpResponse(f"<h1>Ошибка соединения</h1><p>{str(e)}</p>", status=500)
    except Exception as e:
        logger.exception("Unexpected error")
        return HttpResponse(f"<h1>Ошибка</h1><p>{str(e)}</p>", status=500)


@csrf_exempt
def fondy_callback(request):
    """
    Обработка callback от Fondy
    """
    if request.method != 'POST':
        return JsonResponse({"result": "method not allowed"}, status=405)

    data = request.POST.dict() if request.POST else {}
    logger.info("Fondy callback received: %s", data)

    if not data:
        try:
            payload = request.body.decode('utf-8') or ''
            logger.debug("fondy raw body: %s", payload)
            parsed = json.loads(payload) if payload else {}
            # Fondy иногда присылает всё внутри ключа "request" или "data"
            if isinstance(parsed, dict) and 'request' in parsed and isinstance(parsed['request'], dict):
                data = parsed['request']
            else:
                # parsed может быть самой картой полей
                data = parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            logger.exception("Failed to parse JSON body from Fondy callback")
            data = {}

    logger.info("Fondy callback parsed data: %s", data)

    # ПРОВЕРКА СИГНАТУРЫ ПЛАТЕЖА
    # ПРОПУЩЕНО ДЛЯ ТЕСТОВ В ЛОКАЛЬНОЙ СРЕДЕ , ВЕРНУТЬ В ПРОД

    #secret_key = settings.FONDY_SECRET_KEY
    #received_signature = data.get('signature')

    # Удаляем signature из данных для проверки подписи
    #data_for_signature = data.copy()
    #data_for_signature.pop('signature', None)

    # Формируем строку для подписи
    #signature_values = [str(data_for_signature[k]) for k in sorted(data_for_signature.keys())]
    #signature_string = secret_key + '|' + '|'.join(signature_values)
    #calculated_signature = hashlib.sha1(signature_string.encode('utf-8')).hexdigest()

    #if calculated_signature != received_signature:
    #    logger.error("Invalid signature received")
    #    return JsonResponse({"result": "bad signature"}, status=400)

    # Извлекаем fondy_order_id
    fondy_order_id = data.get("order_id") or data.get("orderId") or None
    if not fondy_order_id:
        logger.error("Fondy callback: order_id missing in parsed data")
        return JsonResponse({"result": "missing order_id"}, status=400)

    # Извлекаем link_token из fondy_order_id (формат: {token}_{timestamp})
    try:
        link_token = fondy_order_id.split('_')[0]
        uuid.UUID(link_token)  # Проверяем, что это валидный UUID
    except (ValueError, IndexError):
        logger.error("Invalid fondy_order_id format: %s", fondy_order_id)
        return JsonResponse({"result": "invalid order_id"}, status=400)

    try:
        # Находим Order по fondy_order_id
        order = Order.objects.get(fondy_order_id=fondy_order_id)
        participant_link = order.participant_link

        order_status = data.get("order_status")
        response_code = data.get("response_code")
        response_desc = data.get("response_description", "").lower()
        sender_email = data.get('sender_email')

        mapped_status = FONDY_STATUS_MAPPING.get(order_status, 'pending')

        # Если Fondy прислал decline от банка, но order_status ещё не обновился
        if order_status == "processing" and (
                "decline" in response_desc or str(response_code).startswith("1")
        ):
            mapped_status = "failed"

        # Обновляем статус заказа
        order.status = mapped_status
        order.save()

        # Обновляем статус ссылки участника
        # Маппинг в статусы фронтенда
        frontend_status_map = {
            'paid': 'paid',
            'failed': 'declined',
            'pending': 'pending',
        }
        participant_link.status = frontend_status_map.get(mapped_status, 'pending')
        participant_link.save()

        if sender_email:
            try:
                participant = participant_link.participant
                if hasattr(participant, 'email'):
                    participant.email = sender_email
                    participant.save(update_fields=['email'])
            except:
                logger.exception("Failed to save sender_email to participant for link %s", participant_link.token)

        logger.info("Order %s and link %s updated to status: %s", order.id, participant_link.token, participant_link.status)
        logger.info("Fondy status: %s | response_code: %s | desc: %s", order_status, response_code, response_desc)

        return JsonResponse({"result": "ok"})

    except Order.DoesNotExist:
        logger.error("Order with fondy_order_id %s not found", fondy_order_id)
        return JsonResponse({"result": "order not found"}, status=404)
    except Exception as e:
        logger.exception("Error processing callback for order_id %s", fondy_order_id)
        return JsonResponse({"result": "error"}, status=500)



@csrf_exempt
def payment_success(request):
    token_str = request.GET.get('token')
    if not token_str:
        return HttpResponse("<h1>Оплата успешна!</h1><p>Токен не найден</p>")

    try:
        token_uuid = uuid.UUID(token_str)
        participant_link = get_object_or_404(ParticipantLink, token=token_uuid)
    except ValueError:
        return HttpResponse("<h1>Ошибка</h1><p>Неверный формат токена</p>")

    # Редирект на страницу расчета участника
    return redirect('participant-public', token=participant_link.token)


@csrf_exempt
def payment_failed(request):
    token_str = request.GET.get('token')
    try:
        token_uuid = uuid.UUID(token_str)
        participant_link = get_object_or_404(ParticipantLink, token=token_uuid)
        token_link = f"/p/{participant_link.token}/"
    except (ValueError, TypeError):
        token_link = "#"  # если токен отсутствует или неверный

    return HttpResponse(f"""
    <h1>Оплата не выполнена</h1>
    <p>К сожалению, произошла ошибка при оплате. Пожалуйста, попробуйте еще раз.</p>
    <a href="{token_link}">Вернуться на страницу расчета</a>
    """)
