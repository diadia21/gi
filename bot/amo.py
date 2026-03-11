from amocrm.v2 import tokens, Contact, Lead
import traceback

# ================== НАСТРОЙКИ AMOCRM ==================

CLIENT_ID = "client"
CLIENT_SECRET = "client"
SUBDOMAIN = "sa"
REDIRECT_URL = "https://ya.ru"


def init_amo():
    """
    Инициализация token_manager — вызывается при импорте модуля.
    Используем стандартный FileTokensStorage (.amocrm_tokens).
    """
    tokens.default_token_manager(
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        subdomain=SUBDOMAIN,
        redirect_url=REDIRECT_URL,
        storage=tokens.FileTokensStorage(),
    )


# Инициализируем при импорте
init_amo()


# ================== ЛОГИКА РАБОТЫ С КОНТАКТАМИ И СДЕЛКАМИ ==================

def find_or_create_contact(phone: str, name: str = "", tg_username: str = "") -> Contact:
    """
    Ищем контакт по телефону (через query). Если не найден – создаём новый.
    Возвращаем объект Contact.
    """
    contact = None
    try:
        contact = Contact.objects.get(query=phone)
    except Exception as e:
        # Если поиск упал — считаем, что контакта нет и создаём новый
        # Логируем для диагностики
        print("AMO search contact error:", e)
        contact = None

    if contact:
        return contact

    contact_name = name or (tg_username and f"tg: @{tg_username}") or phone

    try:
        contact = Contact(name=contact_name)
        contact.save()
        return contact
    except Exception as e:
        print("AMO create contact error:", e)
        traceback.print_exc()
        raise


def create_lead_with_contact(
    contact: Contact,
    price: int,
    cart_text: str,
    phone: str,
    tg_info: str = "",
) -> Lead:
    """
    Создаёт сделку и привязывает к ней контакт в момент создания (через _embedded).
    Затем добавляет примечание с корзиной.
    Возвращает объект Lead.
    """
    if not contact or not getattr(contact, "id", None):
        raise ValueError("Contact must exist and have an id before creating lead.")

    lead_name = f"Заказ из Telegram-бота ({phone})"

    # Формируем полезную нагрузку для создания сделки с привязкой контакта
    lead_payload = {
        "name": lead_name,
        "price": price,
        "_embedded": {
            "contacts": [
                {"id": contact.id}
            ]
        }
        # при необходимости можно добавить pipeline_id, status_id, responsible_user_id
    }

    try:
        # Создаём сделку через менеджер объектов, чтобы amoCRM вернул id корректно
        lead = Lead.objects.create(**lead_payload)
    except Exception as e:
        print("AMO create lead error:", e)
        traceback.print_exc()
        raise

    # Получили lead — добавляем примечание
    try:
        note_lines = [
            "Заказ из Telegram-бота",
            f"Телефон: {phone}",
        ]
        if tg_info:
            note_lines.append(tg_info)
        note_lines.append("")
        note_lines.append("Состав корзины:")
        note_lines.append(cart_text)

        note_text = "\n".join(note_lines)

        # NOTE: amoCRM требует поле note_type; используем common и params.text
        # В библиотеке amocrm-api это можно передать как kwargs
        lead.notes.objects.create(note_type="common", params={"text": note_text})
    except Exception as e:
        print("AMO create note error:", e)
        traceback.print_exc()
        # Примечание не получилось, но сделка создана — возвращаем объект сделки
    return lead


def send_order_to_amo(
    phone: str,
    cart_text: str,
    total_price: int,
    tg_fullname: str = "",
    tg_username: str = "",
) -> int:
    """
    Для бота:
    - находит/создаёт контакт,
    - создаёт сделку (с привязкой контакта),
    - добавляет примечание с корзиной.
    Возвращает ID сделки (lead.id).
    """
    tg_info_parts = []
    if tg_fullname:
        tg_info_parts.append(f"Имя: {tg_fullname}")
    if tg_username:
        tg_info_parts.append(f"Username: @{tg_username}")
    tg_info_str = "\n".join(tg_info_parts)

    # Найдём или создадим контакт
    contact = find_or_create_contact(
        phone=phone,
        name=tg_fullname,
        tg_username=tg_username,
    )

    # Создаём сделку с привязкой контакта
    lead = create_lead_with_contact(
        contact=contact,
        price=total_price,
        cart_text=cart_text,
        phone=phone,
        tg_info=tg_info_str,
    )

    # Вернём ID сделки (если есть)
    lead_id = getattr(lead, "id", None)
    return lead_id