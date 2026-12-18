import os
import requests
import xml.etree.ElementTree as ET
from datetime import datetime

URL_1 = os.environ.get("SUPPLIER1_URL")
URL_2 = os.environ.get("SUPPLIER2_URL")
LOGIN_3 = os.environ.get("SUPPLIER3_LOGIN")
PASS_3 = os.environ.get("SUPPLIER3_PASS")

BLISS_LOGIN_URL = "https://bliss-club.com/api/auth/login"
BLISS_FILE_URL = "https://bliss-club.com/api/exports/prom.yml"

MIN_RRC_PRICE = 150.0

OUTPUT_DIR = "public"
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "combined_prom.xml")


def is_in_stock(offer):
    available = offer.get("available", "").strip().lower()
    if available in ("false", "0", "no"):
        return False

    has_qty_tag = False
    for tag_name in ("quantity_in_stock", "stock_quantity", "quantity"):
        qty_tag = offer.find(tag_name)
        if qty_tag is not None and qty_tag.text:
            has_qty_tag = True
            try:
                if float(qty_tag.text.strip()) <= 0:
                    return False
            except ValueError:
                pass

    presence_tag = offer.find("presence")
    if presence_tag is not None and presence_tag.text:
        if presence_tag.text.strip().lower() in ("нет в наличии", "немає в наявності", "out of stock"):
            return False

    if has_qty_tag:
        return True
    return available == "true"


def download_direct(url, name):
    if not url:
        print(f"Пропущено {name}: посилання не вказано в Secrets.")
        return None
    try:
        resp = requests.get(url.strip(), headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
        resp.raise_for_status()
        return ET.fromstring(resp.content)
    except Exception as e:
        print(f"Помилка завантаження {name}: {e}")
        return None


def download_blissclub():
    if not LOGIN_3 or not PASS_3:
        print("Пропущено BlissClub: логін або пароль не вказано в Secrets.")
        return None
    try:
        session = requests.Session()
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        payload = {
            "email": LOGIN_3.strip(),
            "password": PASS_3.strip(),
            "rememberMe": True,
        }
        login_resp = session.post(BLISS_LOGIN_URL, json=payload, headers=headers, timeout=45)
        login_resp.raise_for_status()

        file_headers = {"User-Agent": "Mozilla/5.0"}
        try:
            token = login_resp.json().get("token") or login_resp.json().get("accessToken")
            if token:
                file_headers["Authorization"] = "Bearer " + token
        except Exception:
            pass

        file_resp = session.get(BLISS_FILE_URL, headers=file_headers, timeout=60)
        file_resp.raise_for_status()
        return ET.fromstring(file_resp.content)
    except Exception as e:
        print(f"Помилка BlissClub: {e}")
        return None


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    root = ET.Element("yml_catalog", date=datetime.now().strftime("%Y-%m-%d %H:%M"))
    shop = ET.SubElement(root, "shop")
    ET.SubElement(shop, "name").text = "Мій Магазин"
    ET.SubElement(shop, "company").text = "ФОП"
    ET.SubElement(shop, "url").text = "https://prom.ua"

    currencies = ET.SubElement(shop, "currencies")
    ET.SubElement(currencies, "currency", id="UAH", rate="1")

    all_categories = ET.SubElement(shop, "categories")
    all_offers = ET.SubElement(shop, "offers")

    sources = [
        ("s1_", "SumkiOptom", download_direct(URL_1, "SumkiOptom")),
        ("s2_", "ZooBaza", download_direct(URL_2, "ZooBaza")),
        ("s3_", "BlissClub", download_blissclub()),
    ]

    total_added = 0
    total_skipped = 0

    for prefix, title, src_root in sources:
        if src_root is None:
            continue
        src_shop = src_root.find("shop")
        if src_shop is None:
            print(f"Помилка структури XML у {title}: не знайдено <shop>")
            continue

        # Категорії
        src_cats = src_shop.find("categories")
        if src_cats is not None:
            for cat in src_cats.findall("category"):
                if cat.get("id"):
                    cat.set("id", f"{prefix}{cat.get('id')}")
                if cat.get("parentId"):
                    cat.set("parentId", f"{prefix}{cat.get('parentId')}")
                all_categories.append(cat)

        # Товари
        src_offers = src_shop.find("offers")
        added_src = 0
        skipped_src = 0

        if src_offers is not None:
            for offer in src_offers.findall("offer"):

                # Фільтр наявності
                if not is_in_stock(offer):
                    skipped_src += 1
                    continue

                # Фільтр мінімальної ціни
                price_tag = offer.find("price")
                price_value = None
                if price_tag is not None and price_tag.text:
                    try:
                        price_value = float(price_tag.text.strip())
                    except ValueError:
                        pass

                if price_value is None or price_value < MIN_RRC_PRICE:
                    skipped_src += 1
                    continue

                # Проставляємо available="true"
                offer.set("available", "true")

                # Префікс для id
                if offer.get("id"):
                    offer.set("id", f"{prefix}{offer.get('id')}")

                # Числовий префікс для group_id (Prom.ua приймає лише цифри)
                if offer.get("group_id"):
                    num_prefix = prefix.replace("s", "").replace("_", "")
                    clean_group = "".join(filter(str.isdigit, offer.get("group_id")))
                    if clean_group:
                        offer.set("group_id", f"{num_prefix}{clean_group}")
                    else:
                        del offer.attrib["group_id"]

                # Префікс для артикля + створення <vendorCode> для BlissClub
                vc = offer.find("vendorCode")
                erp = offer.find("erp")
                if vc is not None and vc.text and vc.text.strip():
                    vc.text = f"{prefix}{vc.text.strip()}"
                elif erp is not None and erp.text and erp.text.strip():
                    code_val = f"{prefix}{erp.text.strip()}"
                    erp.text = code_val
                    new_vc = ET.SubElement(offer, "vendorCode")
                    new_vc.text = code_val

                # Префікс для categoryId
                cat_id_tag = offer.find("categoryId")
                if cat_id_tag is not None and cat_id_tag.text:
                    cat_id_tag.text = f"{prefix}{cat_id_tag.text.strip()}"

                all_offers.append(offer)
                added_src += 1

        total_added += added_src
        total_skipped += skipped_src
        print(f"{title}: додано {added_src} товарів, відсіяно {skipped_src}.")

    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ", level=0)
    tree.write(OUTPUT_FILE, encoding="utf-8", xml_declaration=True)
    print(f"Готово! Всього у фінальному файлі: {total_added} товарів (відсіяно: {total_skipped}).")


if __name__ == "__main__":
    main()
