"""
Модуль сканирования накладных и чеков по фото
Использует Tesseract OCR + эвристический парсер
"""

import re
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from decimal import Decimal
from PIL import Image, ImageEnhance, ImageFilter
import pytesseract


def preprocess_image(image_path: str) -> Image.Image:
    """Улучшение изображения перед OCR"""
    img = Image.open(image_path)
    
    # Конвертируем в оттенки серого
    if img.mode != "L":
        img = img.convert("L")
    
    # Увеличиваем контраст
    enhancer = ImageEnhance.Contrast(img)
    img = enhancer.enhance(1.8)
    
    # Небольшое увеличение резкости
    img = img.filter(ImageFilter.SHARPEN)
    
    # Увеличиваем размер, если слишком маленькое
    if img.width < 1000:
        ratio = 1200 / img.width
        new_size = (int(img.width * ratio), int(img.height * ratio))
        img = img.resize(new_size, Image.Resampling.LANCZOS)
    
    return img


def extract_text(image_path: str, lang: str = "rus+eng") -> str:
    """Извлечение текста с изображения"""
    try:
        img = preprocess_image(image_path)
        # --psm 6 = предположить единый блок текста
        custom_config = r"--oem 3 --psm 6"
        text = pytesseract.image_to_string(img, lang=lang, config=custom_config)
        return text
    except Exception as e:
        print(f"Ошибка OCR: {e}")
        return ""


def parse_invoice_lines(text: str) -> List[Dict]:
    """
    Парсинг текста накладной/чека.
    Ищем строки вида:
    Название товара ... количество ... цена ... сумма
    """
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    items = []
    
    # Паттерны для поиска цены и количества
    # Примеры: 12 шт 450.00  5400.00
    #          0.7 1850,00
    #          24*420=10080
    
    price_pattern = re.compile(
        r"(\d+[.,]\d{2}|\d+)\s*(?:₽|руб|RUB)?", re.IGNORECASE
    )
    
    qty_pattern = re.compile(
        r"(\d+[.,]?\d*)\s*(шт|кг|л|мл|бут|уп|кор|г|ml|l|kg)?", re.IGNORECASE
    )
    
    for line in lines:
        # Пропускаем явно служебные строки
        lower = line.lower()
        if any(skip in lower for skip in [
            "итого", "всего", "сумма", "ндс", "поставщик", "покупатель",
            "накладная", "счет", "дата", "инн", "кпп", "банк", "р/с",
            "подпись", "м.п", "директор", "бухгалтер", "страница"
        ]):
            continue
        
        # Пытаемся найти числа в строке
        numbers = re.findall(r"\d+[.,]?\d*", line)
        if len(numbers) < 2:
            continue
        
        # Последнее число часто сумма, предпоследнее — цена
        try:
            # Берём последние 2-3 числа
            nums = [float(n.replace(",", ".")) for n in numbers[-3:]]
            
            if len(nums) >= 2:
                # Эвристика: qty обычно целое или небольшое, price — с копейками или больше
                possible_qty = nums[0]
                possible_price = nums[1]
                
                # Если третье число ≈ qty * price — это сумма
                if len(nums) == 3:
                    if abs(nums[0] * nums[1] - nums[2]) < 1.0:
                        possible_qty = nums[0]
                        possible_price = nums[1]
                    elif abs(nums[1] * nums[0] - nums[2]) < 1.0:
                        possible_qty = nums[1]
                        possible_price = nums[0]
                
                # Название — всё до первого числа
                name_match = re.match(r"^(.+?)(?:\s+\d)", line)
                if name_match:
                    name = name_match.group(1).strip()
                else:
                    # Берём начало строки до чисел
                    name = re.sub(r"[\d.,]+.*$", "", line).strip()
                
                # Очистка названия
                name = re.sub(r"[^\w\s\-а-яА-ЯёЁa-zA-Z%№/()]", " ", name)
                name = re.sub(r"\s+", " ", name).strip()
                
                if len(name) < 3:
                    continue
                if possible_qty <= 0 or possible_price <= 0:
                    continue
                if possible_qty > 10000:  # слишком большое количество
                    continue
                
                items.append({
                    "name": name,
                    "qty": possible_qty,
                    "price": possible_price,
                    "raw_line": line
                })
        except Exception:
            continue
    
    # Убираем дубликаты по названию
    unique = {}
    for item in items:
        key = item["name"].lower()[:40]
        if key not in unique:
            unique[key] = item
    
    return list(unique.values())


def scan_invoice(image_path: str, demo_mode: bool = False) -> Dict:
    """
    Главная функция сканирования.
    Возвращает структуру:
    {
        "success": bool,
        "text": str,
        "items": [{"name": ..., "qty": ..., "price": ...}, ...],
        "supplier": str or None,
        "document": str or None,
        "message": str
    }
    """
    path = Path(image_path)
    if not path.exists() and not demo_mode:
        return {
            "success": False,
            "text": "",
            "items": [],
            "supplier": None,
            "document": None,
            "message": f"Файл не найден: {image_path}"
        }
    
    if demo_mode or not path.exists():
        # Демо-режим — имитация распознавания типичной накладной караоке-бара
        return {
            "success": True,
            "text": "[ДЕМО] Распознанный текст накладной...",
            "items": [
                {"name": "Водка Белуга 0.5л", "qty": 12, "price": 890.0},
                {"name": "Виски Jameson 0.7л", "qty": 6, "price": 2150.0},
                {"name": "Джин Beefeater 0.7л", "qty": 4, "price": 1680.0},
                {"name": "Сок Rich Апельсин 1л", "qty": 24, "price": 115.0},
                {"name": "Сироп Monin Ваниль 1л", "qty": 3, "price": 620.0},
                {"name": "Лимон свежий", "qty": 40, "price": 28.0},
                {"name": "Лёд в мешках 5кг", "qty": 10, "price": 180.0},
            ],
            "supplier": "ООО АлкогольТрейд",
            "document": "ТН-45821",
            "message": "ДЕМО-РЕЖИМ: показаны типичные позиции для караоке-бара"
        }
    
    print("🔍 Распознаю документ...")
    text = extract_text(str(path))
    
    if not text or len(text.strip()) < 20:
        return {
            "success": False,
            "text": text,
            "items": [],
            "supplier": None,
            "document": None,
            "message": "Не удалось распознать текст. Попробуйте более чёткое фото."
        }
    
    items = parse_invoice_lines(text)
    
    # Пытаемся найти поставщика и номер документа
    supplier = None
    document = None
    
    for line in text.splitlines()[:15]:
        lower = line.lower()
        if "ооо" in lower or "ип " in lower or "зао" in lower or "пао" in lower:
            supplier = line.strip()[:80]
        if any(x in lower for x in ["накладная", "торг-12", "упд", "счёт", "счет-фактура"]):
            # Ищем номер
            num = re.search(r"[№#]?\s*([А-ЯA-Z0-9\-/]+)", line)
            if num:
                document = num.group(1)
    
    return {
        "success": True,
        "text": text,
        "items": items,
        "supplier": supplier,
        "document": document,
        "message": f"Распознано позиций: {len(items)}"
    }


def generate_sku(name: str) -> str:
    """Генерация SKU из названия"""
    # Берём первые буквы слов + случайный суффикс
    words = re.findall(r"[а-яА-ЯёЁa-zA-Z0-9]+", name)
    if not words:
        return "ITEM_" + str(abs(hash(name)) % 10000)
    
    base = "".join(w[:3].upper() for w in words[:3])
    return f"{base}_{abs(hash(name)) % 1000:03d}"
