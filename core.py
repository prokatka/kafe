"""
NightFlow Core v0.3
Ядро: склад + производство + техкарты + продажи
"""

from __future__ import annotations
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any
from decimal import Decimal, ROUND_HALF_UP
from copy import deepcopy

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)

def money(v) -> Decimal:
    return Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

def load(path: Path, default):
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
    return default

def save(path: Path, data):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
    except Exception as e:
        print(f"Save error {path.name}: {e}")


class NightFlow:
    def __init__(self):
        self.products: Dict[str, dict] = load(DATA_DIR / "products.json", {})
        self.recipes: Dict[str, dict] = load(DATA_DIR / "recipes.json", {})
        self.movements: List[dict] = load(DATA_DIR / "movements.json", [])
        self.sales: List[dict] = load(DATA_DIR / "sales.json", [])
        # Остатки по местам хранения: warehouse / production
        self.stock: Dict[str, Dict[str, float]] = load(DATA_DIR / "stock.json", {
            "warehouse": {},
            "production": {}
        })

    def _save_all(self):
        save(DATA_DIR / "products.json", self.products)
        save(DATA_DIR / "recipes.json", self.recipes)
        save(DATA_DIR / "movements.json", self.movements)
        save(DATA_DIR / "sales.json", self.sales)
        save(DATA_DIR / "stock.json", self.stock)

    # ---------- Номенклатура ----------
    def guess_category(self, name: str) -> str:
        n = name.lower()
        alcohol = ["водка", "виски", "джин", "ром", "текила", "коньяк", "ликер", "ликёр",
                   "вино", "пиво", "шампанск", "whiskey", "vodka", "gin", "rum", "wine", "beer"]
        food = ["сок", "морс", "сироп", "лимон", "лайм", "лёд", "лед", "мята", "сахар",
                "juice", "syrup", "lemon", "ice", "мясо", "рыба", "сыр", "хлеб", "соус"]
        supply = ["бокал", "стакан", "трубочк", "салфетк", "glass", "straw"]
        if any(k in n for k in alcohol): return "алкоголь"
        if any(k in n for k in food): return "продукты"
        if any(k in n for k in supply): return "расходники"
        return "прочее"

    def guess_unit(self, name: str) -> str:
        n = name.lower()
        if any(x in n for x in ["0.5л", "0.7л", "0.75л", "1л", "литр"]): return "шт"
        if "кг" in n: return "кг"
        if "мл" in n: return "мл"
        return "шт"

    def generate_sku(self, name: str) -> str:
        words = re.findall(r"[а-яА-ЯёЁa-zA-Z0-9]+", name)
        base = "".join(w[:3].upper() for w in words[:3]) if words else "ITEM"
        sku = f"{base}_{abs(hash(name)) % 1000:03d}"
        i = 1
        while sku in self.products:
            sku = f"{base}_{abs(hash(name)) % 1000:03d}_{i}"
            i += 1
        return sku

    def find_by_name(self, name: str) -> Optional[str]:
        nl = name.lower().strip()
        for sku, p in self.products.items():
            if p["name"].lower() == nl:
                return sku
            if nl in p["name"].lower() or p["name"].lower() in nl:
                return sku
        return None

    def ensure_product(self, name: str, unit: str = None, category: str = None) -> str:
        existing = self.find_by_name(name)
        if existing:
            return existing
        sku = self.generate_sku(name)
        self.products[sku] = {
            "sku": sku,
            "name": name,
            "unit": unit or self.guess_unit(name),
            "category": category or self.guess_category(name),
            "avg_cost": 0.0,
            "total_value": 0.0
        }
        self.stock["warehouse"].setdefault(sku, 0.0)
        self.stock["production"].setdefault(sku, 0.0)
        self._save_all()
        return sku

    def add_product(self, name: str, unit: str = "шт", category: str = "прочее") -> str:
        return self.ensure_product(name, unit, category)

    # ---------- Остатки ----------
    def get_qty(self, sku: str, location: str = "warehouse") -> float:
        return float(self.stock.get(location, {}).get(sku, 0.0))

    def _set_qty(self, sku: str, location: str, qty: float):
        if location not in self.stock:
            self.stock[location] = {}
        self.stock[location][sku] = round(max(0.0, qty), 3)

    def get_stock(self, location: str = None) -> List[dict]:
        result = []
        locations = [location] if location else ["warehouse", "production"]
        for loc in locations:
            for sku, qty in self.stock.get(loc, {}).items():
                if qty <= 0:
                    continue
                p = self.products.get(sku, {"name": sku, "unit": "шт", "category": "прочее", "avg_cost": 0})
                result.append({
                    "sku": sku,
                    "name": p["name"],
                    "qty": qty,
                    "unit": p.get("unit", "шт"),
                    "category": p.get("category", "прочее"),
                    "avg_cost": p.get("avg_cost", 0),
                    "location": loc,
                    "value": round(qty * p.get("avg_cost", 0), 2)
                })
        return sorted(result, key=lambda x: (x["location"], x["category"], x["name"]))

    # ---------- Приход на склад ----------
    def receipt_to_warehouse(self, items: List[dict], supplier: str = "", document: str = "") -> dict:
        """
        items = [{"name": "...", "qty": 10, "price": 100}, ...]
        или {"sku": "...", "qty": ..., "price": ...}
        """
        total = Decimal("0")
        by_cat: Dict[str, Decimal] = {}
        created = []

        for it in items:
            name = it.get("name", "")
            qty = float(it.get("qty", 0))
            price = money(it.get("price", 0))
            if qty <= 0:
                continue

            sku = it.get("sku")
            if not sku:
                sku = self.ensure_product(name)
                created.append(self.products[sku]["name"])
            elif sku not in self.products:
                sku = self.ensure_product(name or sku)

            p = self.products[sku]
            # обновляем среднюю себестоимость
            old_qty_total = self.get_qty(sku, "warehouse") + self.get_qty(sku, "production")
            old_value = Decimal(str(p.get("total_value", 0)))
            new_value = old_value + price * Decimal(str(qty))
            new_total_qty = old_qty_total + qty
            p["avg_cost"] = float(money(new_value / Decimal(str(new_total_qty)))) if new_total_qty > 0 else 0.0
            p["total_value"] = float(money(new_value))

            # увеличиваем остаток на складе
            current = self.get_qty(sku, "warehouse")
            self._set_qty(sku, "warehouse", current + qty)

            self.movements.append({
                "type": "receipt_warehouse",
                "datetime": datetime.now().isoformat(),
                "sku": sku,
                "name": p["name"],
                "qty": qty,
                "price": float(price),
                "supplier": supplier,
                "document": document,
                "location": "warehouse"
            })

            cat = p["category"]
            by_cat[cat] = by_cat.get(cat, Decimal("0")) + price * Decimal(str(qty))
            total += price * Decimal(str(qty))

        self._save_all()
        return {
            "success": True,
            "total": float(total),
            "by_category": {k: float(v) for k, v in by_cat.items()},
            "created_products": created,
            "message": f"Приход на склад оформлен на {float(total):.2f} ₽"
        }

    # ---------- Перемещение на производство ----------
    def transfer_to_production(self, items: List[dict]) -> dict:
        """
        items = [{"sku": "...", "qty": 5}, ...] или по name
        """
        transferred = []
        errors = []

        for it in items:
            sku = it.get("sku")
            if not sku and it.get("name"):
                sku = self.find_by_name(it["name"])
            if not sku or sku not in self.products:
                errors.append(f"Не найден: {it.get('name') or it.get('sku')}")
                continue

            qty = float(it.get("qty", 0))
            available = self.get_qty(sku, "warehouse")
            if available < qty - 0.001:
                errors.append(f"{self.products[sku]['name']}: на складе {available}, нужно {qty}")
                continue

            self._set_qty(sku, "warehouse", available - qty)
            prod_qty = self.get_qty(sku, "production")
            self._set_qty(sku, "production", prod_qty + qty)

            self.movements.append({
                "type": "transfer_to_production",
                "datetime": datetime.now().isoformat(),
                "sku": sku,
                "name": self.products[sku]["name"],
                "qty": qty,
                "from": "warehouse",
                "to": "production"
            })
            transferred.append({"sku": sku, "name": self.products[sku]["name"], "qty": qty})

        self._save_all()
        return {
            "success": len(errors) == 0,
            "transferred": transferred,
            "errors": errors,
            "message": f"Перемещено позиций: {len(transferred)}" + (f", ошибок: {len(errors)}" if errors else "")
        }

    # ---------- Технологические карты ----------
    def create_recipe(self, code: str, name: str, ingredients: List[dict],
                      selling_price: float, category: str = "коктейль",
                      output_qty: float = 1.0) -> dict:
        """
        ingredients = [{"sku": "...", "qty": 0.05}, ...] или {"name": "...", "qty": ...}
        """
        resolved = []
        for ing in ingredients:
            sku = ing.get("sku")
            if not sku and ing.get("name"):
                sku = self.ensure_product(ing["name"])
            if not sku:
                continue
            resolved.append({
                "sku": sku,
                "qty": float(ing["qty"]),
                "unit": self.products.get(sku, {}).get("unit", "шт")
            })

        self.recipes[code] = {
            "code": code,
            "name": name,
            "category": category,
            "ingredients": resolved,
            "selling_price": float(selling_price),
            "output_qty": float(output_qty),
            "created": datetime.now().isoformat()
        }
        self._save_all()
        cost = self.recipe_cost(code)
        return {
            "success": True,
            "code": code,
            "cost": cost,
            "margin": float(selling_price) - cost,
            "message": f"Техкарта «{name}» создана. Себестоимость: {cost:.2f} ₽"
        }

    def recipe_cost(self, code: str) -> float:
        if code not in self.recipes:
            return 0.0
        total = Decimal("0")
        for ing in self.recipes[code]["ingredients"]:
            sku = ing["sku"]
            qty = Decimal(str(ing["qty"]))
            avg = Decimal(str(self.products.get(sku, {}).get("avg_cost", 0)))
            total += avg * qty
        return float(money(total))

    def list_recipes(self) -> List[dict]:
        result = []
        for code, r in self.recipes.items():
            cost = self.recipe_cost(code)
            price = r["selling_price"]
            result.append({
                "code": code,
                "name": r["name"],
                "category": r.get("category", ""),
                "selling_price": price,
                "cost": cost,
                "margin": price - cost,
                "margin_pct": round((price - cost) / price * 100, 1) if price else 0,
                "ingredients": r["ingredients"]
            })
        return result

    # ---------- Списание по техкарте (производство / продажа) ----------
    def produce_or_sell(self, recipe_code: str, quantity: float = 1.0,
                        location: str = "production",
                        as_sale: bool = True, room: str = "Зал") -> dict:
        """
        Списывает ингредиенты с указанного места (обычно production).
        Если as_sale=True — фиксирует продажу.
        """
        if recipe_code not in self.recipes:
            return {"success": False, "message": "Техкарта не найдена"}

        r = self.recipes[recipe_code]
        cost_total = Decimal("0")
        used = []

        for _ in range(int(quantity) if quantity == int(quantity) else 1):
            # для дробного количества просто умножаем
            pass

        factor = Decimal(str(quantity))
        for ing in r["ingredients"]:
            sku = ing["sku"]
            need = float(Decimal(str(ing["qty"])) * factor)
            available = self.get_qty(sku, location)
            if available < need - 0.001:
                return {
                    "success": False,
                    "message": f"Недостаточно «{self.products.get(sku, {}).get('name', sku)}» "
                               f"в {location}: есть {available}, нужно {need}"
                }

        # списываем
        for ing in r["ingredients"]:
            sku = ing["sku"]
            need = float(Decimal(str(ing["qty"])) * factor)
            current = self.get_qty(sku, location)
            self._set_qty(sku, location, current - need)
            avg = Decimal(str(self.products.get(sku, {}).get("avg_cost", 0)))
            line_cost = avg * Decimal(str(need))
            cost_total += line_cost
            used.append({
                "sku": sku,
                "name": self.products.get(sku, {}).get("name", sku),
                "qty": need,
                "cost": float(money(line_cost))
            })
            self.movements.append({
                "type": "write_off",
                "datetime": datetime.now().isoformat(),
                "sku": sku,
                "name": self.products.get(sku, {}).get("name", sku),
                "qty": need,
                "cost": float(money(line_cost)),
                "reason": f"{'продажа' if as_sale else 'производство'} «{r['name']}»",
                "location": location
            })

        cost_total = money(cost_total)
        revenue = money(Decimal(str(r["selling_price"])) * factor) if as_sale else Decimal("0")

        if as_sale:
            self.sales.append({
                "datetime": datetime.now().isoformat(),
                "recipe": recipe_code,
                "name": r["name"],
                "qty": float(quantity),
                "revenue": float(revenue),
                "cost": float(cost_total),
                "margin": float(revenue - cost_total),
                "room": room,
                "category": r.get("category", "прочее")
            })

        self._save_all()
        return {
            "success": True,
            "name": r["name"],
            "qty": float(quantity),
            "revenue": float(revenue),
            "cost": float(cost_total),
            "margin": float(revenue - cost_total),
            "used": used,
            "message": f"{'Продано' if as_sale else 'Произведено'}: {r['name']} × {quantity}"
        }

    def sales_report(self) -> dict:
        if not self.sales:
            return {"total_revenue": 0, "total_cost": 0, "total_margin": 0, "by_category": {}, "by_room": {}}
        total_rev = sum(s["revenue"] for s in self.sales)
        total_cost = sum(s["cost"] for s in self.sales)
        by_cat, by_room = {}, {}
        for s in self.sales:
            by_cat[s.get("category", "прочее")] = by_cat.get(s.get("category", "прочее"), 0) + s["revenue"]
            by_room[s.get("room", "Зал")] = by_room.get(s.get("room", "Зал"), 0) + s["revenue"]
        return {
            "total_revenue": total_rev,
            "total_cost": total_cost,
            "total_margin": total_rev - total_cost,
            "margin_pct": round((total_rev - total_cost) / total_rev * 100, 1) if total_rev else 0,
            "by_category": by_cat,
            "by_room": by_room,
            "count": len(self.sales)
        }
