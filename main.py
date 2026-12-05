#!/usr/bin/env python3
"""
NightFlow v0.3 — консольная версия
Склад + Производство + Техкарты + Продажи + OCR
"""

from core import NightFlow
from ocr_scanner import scan_invoice

def print_stock(nf: NightFlow, location=None):
    items = nf.get_stock(location)
    if not items:
        print("Пусто")
        return
    current_loc = None
    for it in items:
        if it["location"] != current_loc:
            current_loc = it["location"]
            title = "СКЛАД" if current_loc == "warehouse" else "ПРОИЗВОДСТВО"
            print(f"\n=== {title} ===")
        print(f"  {it['name']:30} {it['qty']:8.3f} {it['unit']:4}  "
              f"ср. {it['avg_cost']:7.2f} ₽  [{it['category']}]")

def main():
    nf = NightFlow()

    if not nf.products:
        print("Загружаю демо-данные...")
        nf.receipt_to_warehouse([
            {"name": "Водка 0.5л", "qty": 24, "price": 420},
            {"name": "Виски 0.7л", "qty": 12, "price": 1850},
            {"name": "Сок апельсиновый", "qty": 20, "price": 95},
            {"name": "Лимон", "qty": 50, "price": 25},
            {"name": "Лёд", "qty": 30, "price": 15},
            {"name": "Сироп сахарный", "qty": 5, "price": 180},
        ], supplier="АлкогольОпт", document="Накл-001")

        nf.create_recipe("COCK_OTVERT", "Отвертка", [
            {"name": "Водка 0.5л", "qty": 0.05},
            {"name": "Сок апельсиновый", "qty": 0.15},
            {"name": "Лёд", "qty": 0.1},
            {"name": "Лимон", "qty": 0.1},
        ], selling_price=450, category="коктейль")

        nf.create_recipe("SHOT_VODKA", "Стопка водки", [
            {"name": "Водка 0.5л", "qty": 0.05},
        ], selling_price=250, category="алкоголь")
        print("Демо готово.\n")

    while True:
        print("\n" + "=" * 52)
        print("  NightFlow 0.3  |  Склад → Производство → Продажа")
        print("=" * 52)
        print("1. Остатки (склад + производство)")
        print("2. Приход на СКЛАД (вручную)")
        print("3. Приход на СКЛАД по ФОТО / демо")
        print("4. Переместить со склада → в ПРОИЗВОДСТВО")
        print("5. Техкарты (список + создание)")
        print("6. Продать по техкарте (списание с производства)")
        print("7. Отчёт по продажам")
        print("0. Выход")
        print("-" * 52)

        choice = input("Выбор: ").strip()

        if choice == "0":
            break

        elif choice == "1":
            print_stock(nf)

        elif choice == "2":
            print("Формат: название; кол-во; цена   (пустая строка — конец)")
            items = []
            while True:
                line = input("> ").strip()
                if not line:
                    break
                parts = [p.strip() for p in line.split(";")]
                if len(parts) >= 3:
                    try:
                        items.append({
                            "name": parts[0],
                            "qty": float(parts[1].replace(",", ".")),
                            "price": float(parts[2].replace(",", "."))
                        })
                    except ValueError:
                        print("Ошибка формата")
            if items:
                supplier = input("Поставщик: ").strip() or "Поставщик"
                doc = input("Документ: ").strip() or ""
                res = nf.receipt_to_warehouse(items, supplier, doc)
                print(res["message"])
                if res["created_products"]:
                    print("Созданы новые товары:", ", ".join(res["created_products"]))
                print("Разделение расходов:", res["by_category"])

        elif choice == "3":
            print("1 — путь к фото, 2 — демо")
            sub = input("→ ").strip()
            if sub == "2":
                result = scan_invoice("", demo_mode=True)
            else:
                path = input("Путь к фото: ").strip().strip('"')
                result = scan_invoice(path)
            if not result["success"]:
                print(result["message"])
                continue
            print(result["message"])
            for i, it in enumerate(result["items"], 1):
                print(f"  {i}. {it['name'][:40]:40} {it['qty']:8.2f} × {it['price']:8.2f}")
            if input("Оформить приход? (y/n): ").strip().lower() != "y":
                continue
            items = [{"name": it["name"], "qty": it["qty"], "price": it["price"]} for it in result["items"]]
            supplier = result.get("supplier") or input("Поставщик: ").strip() or "Поставщик"
            doc = result.get("document") or input("Документ: ").strip() or ""
            res = nf.receipt_to_warehouse(items, supplier, doc)
            print(res["message"])
            if res["created_products"]:
                print("Новые товары:", ", ".join(res["created_products"]))

        elif choice == "4":
            print("Остатки на складе:")
            wh = [x for x in nf.get_stock("warehouse")]
            for i, it in enumerate(wh, 1):
                print(f"  {i}. {it['name']:30} {it['qty']:8.3f}")
            print("Введите: номер количество  (пустая строка — конец)")
            to_move = []
            while True:
                line = input("> ").strip()
                if not line:
                    break
                try:
                    idx, qty = line.split()
                    idx, qty = int(idx) - 1, float(qty)
                    if 0 <= idx < len(wh):
                        to_move.append({"sku": wh[idx]["sku"], "qty": qty})
                except Exception:
                    print("Формат: номер количество")
            if to_move:
                res = nf.transfer_to_production(to_move)
                print(res["message"])
                for e in res.get("errors", []):
                    print("  ⚠", e)

        elif choice == "5":
            print("\n--- Техкарты ---")
            for r in nf.list_recipes():
                print(f"{r['name']:28} {r['selling_price']:6.0f} ₽ | "
                      f"себест. {r['cost']:7.2f} | маржа {r['margin']:7.2f} ({r['margin_pct']}%)")
            if input("\nСоздать новую? (y/n): ").strip().lower() == "y":
                code = input("Код: ").strip().upper()
                name = input("Название: ").strip()
                price = float(input("Цена продажи: ").replace(",", "."))
                cat = input("Категория (коктейль/алкоголь/кухня): ").strip() or "коктейль"
                print("Ингредиенты: название; количество   (пустая строка — конец)")
                ings = []
                while True:
                    line = input("> ").strip()
                    if not line:
                        break
                    parts = [p.strip() for p in line.split(";")]
                    if len(parts) >= 2:
                        ings.append({"name": parts[0], "qty": float(parts[1].replace(",", "."))})
                if ings:
                    res = nf.create_recipe(code, name, ings, price, cat)
                    print(res["message"])

        elif choice == "6":
            recipes = nf.list_recipes()
            if not recipes:
                print("Нет техкарт")
                continue
            for i, r in enumerate(recipes, 1):
                print(f"  {i}. {r['name']} — {r['selling_price']} ₽")
            try:
                idx = int(input("Номер: ")) - 1
                qty = float(input("Количество: ") or "1")
                room = input("Зал/комната: ").strip() or "Зал"
                code = recipes[idx]["code"]
                res = nf.produce_or_sell(code, qty, location="production", as_sale=True, room=room)
                print(res["message"])
                if res["success"]:
                    print(f"  Выручка: {res['revenue']} ₽ | Себест: {res['cost']} ₽ | Маржа: {res['margin']} ₽")
            except Exception as e:
                print("Ошибка:", e)

        elif choice == "7":
            rep = nf.sales_report()
            print(f"\nВыручка:      {rep['total_revenue']:.2f} ₽")
            print(f"Себестоимость: {rep['total_cost']:.2f} ₽")
            print(f"Маржа:        {rep['total_margin']:.2f} ₽ ({rep.get('margin_pct', 0)}%)")
            print("По категориям:", rep["by_category"])
            print("По залам:     ", rep["by_room"])

        else:
            print("Неизвестная команда")

if __name__ == "__main__":
    main()
