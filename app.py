import csv
import io
import random
import re
import unicodedata
from datetime import date
from pathlib import Path
from urllib.error import URLError
from urllib.parse import quote

import streamlit as st


DATA_DIRECTORY = Path(__file__).parent

# ★ ここにGoogleスプレッドシートのIDを設定してください
# 例: https://docs.google.com/spreadsheets/d/【ここがSPREADSHEET_ID】/edit
SPREADSHEET_ID = "1CIgCWaz7y6HswMyNh-BFzFcdgA9iFiISarSbnFYwm-s"

# 各シートのタブ名
SHEET_NAMES = {
    "ingredients": "総データ",
    "wellness_list": "プチ養生_プチ養生一覧-v4_最新",
    "symptom_advice": "プチ養生_症状別おすすめ養生-v5_最新",
    "recipe": "プチ養生_レシピ-v10_最新",
    "herb_spice": "ハーブ・スパイス",
}

# もしタブ名が異なる場合やGIDで指定したい場合は、数値のGIDを設定してください（例: {"ingredients": "0"}）
SHEET_GIDS: dict[str, str] = {}


def resolve_data_file(*prefixes: str) -> Path:
    matching_files: list[Path] = []
    for prefix in prefixes:
        stem = Path(prefix).stem
        matching_files.extend(DATA_DIRECTORY.glob(f"{stem}*.csv"))

    if matching_files:
        unique_files = list({p.resolve(): p for p in matching_files}.values())
        unique_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return unique_files[0]

    return DATA_DIRECTORY / prefixes[0]


DATA_PATH = resolve_data_file("総データ_oll")
WELLNESS_LIST_PATH = resolve_data_file("プチ養生_プチ養生一覧", "プチ養生 - プチ養生一覧")
SYMPTOM_ADVICE_PATH = resolve_data_file("プチ養生_症状別おすすめ養生", "プチ養生 - 症状別おすすめ養生")
RECIPE_PATH = resolve_data_file("プチ養生_レシピ", "プチ養生 - レシピ")
HERB_SPICE_PATH = resolve_data_file("ハーブ・スパイス配合", "ハーブスパイス配合")
PAGE_SIZE = 12
RESULT_COLUMNS = 6
WELLNESS_PAGE = st.query_params.get("page") == "wellness"
RECIPE_PAGE = st.query_params.get("page") == "recipe"
SYMPTOM_PAGE = st.query_params.get("page") == "symptom"
SEARCH_FIELDS = (
    "食材名",
    "検索用キーワード",
)
DISPLAY_FIELDS = (
    "食材名",
    "分類",
    "五性",
    "五味",
    "帰経",
    "薬膳効能",
    "薬膳効能・作用",
    "相性の良い証・体調",
    "おすすめの症状・不調",
    "おすすめの組み合わせ・スパイス",
    "備考・料理例",
    "注意点・摂取のコツ",
    "避けたほうがよい体質・証",
)
RECIPE_FIELDS = ("食べ合わせ・摂取時の注意点",)
NUTRITION_FIELDS = (
    "カロリー(kcal)",
    "タンパク質(g)",
    "脂質(g)",
    "炭水化物(g)",
    "数値の基準・補足",
    "主な栄養素(100gあたり)",
    "栄養学で期待される効果・効能",
)


def build_sheet_csv_url(key: str) -> str | None:
    sheet_id = SPREADSHEET_ID.strip()
    if not sheet_id:
        return None

    gid = (SHEET_GIDS.get(key) or "").strip()
    if gid:
        return f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={quote(gid)}"

    sheet_name = (SHEET_NAMES.get(key) or "").strip()
    if sheet_name:
        return (
            f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq"
            f"?tqx=out:csv&sheet={quote(sheet_name)}"
        )
    return None


@st.cache_data(ttl=300, show_spinner=False)
def fetch_csv_text_from_url(url: str) -> str:
    import urllib.request

    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        raw_bytes = response.read()
    return raw_bytes.decode("utf-8-sig")


def read_rows_from_source(key: str, fallback_path: Path) -> tuple[list[str], list[dict[str, str]], str]:
    url = build_sheet_csv_url(key)
    if url:
        try:
            csv_text = fetch_csv_text_from_url(url)
            reader = csv.DictReader(io.StringIO(csv_text))
            fieldnames = list(reader.fieldnames or [])
            rows = [dict(row) for row in reader]
            source_label = f"Googleスプレッドシート ({SHEET_NAMES.get(key, key)})"
            return fieldnames, rows, source_label
        except Exception as exc:
            if not fallback_path.is_file():
                raise RuntimeError(
                    f"Googleスプレッドシート ({SHEET_NAMES.get(key, key)}) の読み込みに失敗しました。"
                    "共有設定が「リンクを知っている全員（閲覧者）」になっているか、シート名・IDを確認してください。"
                    f"\n詳細: {exc}"
                ) from exc

    if not fallback_path.is_file():
        raise FileNotFoundError(
            f"データが見つかりません。SPREADSHEET_ID を設定するか、ローカルCSVを配置してください: {fallback_path.name}"
        )

    with fallback_path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        fieldnames = list(reader.fieldnames or [])
        rows = [dict(row) for row in reader]
    return fieldnames, rows, fallback_path.name


def load_ingredients() -> list[dict[str, str]]:
    fieldnames, ingredients, source_name = read_rows_from_source("ingredients", DATA_PATH)
    required_fields = set(DISPLAY_FIELDS + SEARCH_FIELDS + ("食材ID",))
    required_columns = required_fields | set(RECIPE_FIELDS) | set(NUTRITION_FIELDS)
    if not fieldnames or not required_columns.issubset(fieldnames):
        raise ValueError("列名が想定と異なります。食材データの形式を確認してください。")

    if not ingredients:
        raise ValueError(f"{source_name} に食材データがありません。")

    ingredient_ids = [
        (ingredient.get("食材ID") or "").strip() for ingredient in ingredients
    ]
    if any(not ingredient_id for ingredient_id in ingredient_ids):
        raise ValueError("食材IDが空のレコードがあります。データを確認してください。")

    for row_number, ingredient in enumerate(ingredients, start=2):
        if None in ingredient or any(
            not (ingredient.get(field) or "").strip()
            for field in required_fields
            if field != "食材ID"
        ):
            raise ValueError(
                f"{source_name} の{row_number}行目に空欄または列数の不整合があります。"
            )

    if len(set(ingredient_ids)) != len(ingredient_ids):
        raise ValueError("食材IDが重複しています。食材IDを一意にしてください。")

    return ingredients


def load_wellness_data() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    datasets = (
        (
            "wellness_list",
            WELLNESS_LIST_PATH,
            (
                "ID",
                "タイトル",
                "分類",
                "対象季節",
                "対象の悩み・体質",
                "アドバイス本文",
                "おすすめの食材",
                "ポイント・コツ",
            ),
        ),
        (
            "symptom_advice",
            SYMPTOM_ADVICE_PATH,
            (
                "症状ID",
                "症状名",
                "主な原因・タイプ（東洋医学）",
                "おすすめの食材・生薬",
                "養生法・アドバイス",
                "避けたいこと",
            ),
        ),
    )
    loaded_datasets = []
    for key, path, required_fields in datasets:
        fieldnames, rows, source_name = read_rows_from_source(key, path)
        if not fieldnames or not set(required_fields).issubset(fieldnames):
            raise ValueError(f"{source_name} の列名が想定と異なります。")

        id_field = required_fields[0]
        identifiers = []
        for row_number, row in enumerate(rows, start=2):
            if None in row or any(not (row.get(field) or "").strip() for field in required_fields):
                raise ValueError(f"{source_name} の{row_number}行目に空欄または列数の不整合があります。")
            identifiers.append(row[id_field].strip())
        if not rows:
            raise ValueError(f"{source_name} にデータがありません。")
        if len(identifiers) != len(set(identifiers)):
            raise ValueError(f"{source_name} でIDが重複しています。")

        loaded_datasets.append(rows)

    return loaded_datasets[0], loaded_datasets[1]


def load_recipe_data() -> list[dict[str, str]]:
    fieldnames, recipes, source_name = read_rows_from_source("recipe", RECIPE_PATH)
    required_fields = (
        "レシピID",
        "レシピ名",
        "分類",
        "調理時間・調理法",
        "主な薬膳食材",
        "主な効能",
        "材料",
        "作り方",
        "ポイント",
        "この症状で悩んでいる人におすすめ！",
    )
    if not fieldnames or not set(required_fields).issubset(fieldnames):
        raise ValueError(f"{source_name} の列名が想定と異なります。")

    if not recipes:
        raise ValueError(f"{source_name} にレシピデータがありません。")

    for row_number, row in enumerate(recipes, start=2):
        if None in row or any(not (row.get(field) or "").strip() for field in required_fields):
            raise ValueError(f"{source_name} の{row_number}行目に空欄があります。")

    recipe_ids = [row["レシピID"].strip() for row in recipes]
    if len(recipe_ids) != len(set(recipe_ids)):
        raise ValueError(f"{source_name} でレシピIDが重複しています。")

    return recipes


def load_herb_spice_data() -> tuple[list[str], list[dict[str, str]], str]:
    url = build_sheet_csv_url("herb_spice")
    try:
        if url:
            csv_text = fetch_csv_text_from_url(url)
            source_name = f"Googleスプレッドシート ({SHEET_NAMES['herb_spice']})"
        elif HERB_SPICE_PATH.is_file():
            csv_text = HERB_SPICE_PATH.read_text(encoding="utf-8-sig")
            source_name = HERB_SPICE_PATH.name
        else:
            return [], [], ""

        parsed_entries: list[dict[str, str]] = []
        classification_references: list[tuple[set[str], str]] = []
        current: dict[str, str] | None = None
        composition: list[str] = []
        classification_lines: list[str] = []

        for index, row in enumerate(csv.reader(io.StringIO(csv_text))):
            if index == 0:
                cells = list(row) + [""] * max(0, 3 - len(row))
                names_match = re.search(
                    r"ハーブ・スパイス名 \(生薬名\) (.*?) 🌿 用途別オリジナル",
                    cells[1],
                )
                categories_match = re.search(
                    r"分類・使用部位 (.*?) 想定仕上がり量",
                    cells[2],
                )
                if names_match and categories_match:
                    spice_names = re.findall(
                        r"[^\s]+\s+\([^)]*\)",
                        names_match.group(1),
                    )
                    categories = categories_match.group(1).split()
                    for spice_name, category in zip(spice_names, categories):
                        aliases = [
                            re.sub(r"\s*\([^)]*\)", "", spice_name).strip(),
                            *re.findall(r"[（(]([^）)]*)[）)]", spice_name),
                        ]
                        normalized_aliases = {
                            normalize_symptom_text(token)
                            for alias in aliases
                            for token in re.split(r"[・、,，/／]", alias)
                            if token.strip()
                        }
                        classification_references.append(
                            (normalized_aliases, category)
                        )
                continue

            cells = list(row) + [""] * max(0, 9 - len(row))
            title = (cells[1] or "").strip()
            yield_or_category = (cells[2] or "").strip()
            ingredient = (cells[3] or "").strip()

            if title:
                if current:
                    current["配合内容"] = "\n".join(composition)
                    current["分類・使用部位"] = "\n".join(classification_lines)
                    parsed_entries.append(current)
                current = {
                    "配合名": title,
                    "分類": "配合レシピ",
                    "分量": yield_or_category,
                    "配合量": "",
                    "ハーブ・スパイス": "",
                    "配合内容": "",
                    "分類・使用部位": "",
                    "使用量・使い方": "",
                    "用途・効能": "",
                    "注意点・保存方法": "",
                }
                composition = []
                classification_lines = []

            if current and ingredient and not ingredient.startswith("【"):
                grams = (cells[6] or "").strip()
                if grams:
                    grams = re.sub(r"\s*[gGｇＧ]\s*$", "", grams)
                    grams = re.sub(r"\.0$", "", grams)
                    composition.append(f"{ingredient}：{grams}グラム")
                    ingredient_aliases = {
                        normalize_symptom_text(token)
                        for alias in (
                            re.sub(r"\s*\([^)]*\)", "", ingredient).strip(),
                            *re.findall(r"[（(]([^）)]*)[）)]", ingredient),
                        )
                        for token in re.split(r"[・、,，/／]", alias)
                        if token.strip()
                    }
                    matches = []
                    for aliases, category in classification_references:
                        matched_aliases = [
                            (ingredient_alias, reference_alias)
                            for ingredient_alias in ingredient_aliases
                            for reference_alias in aliases
                            if ingredient_alias == reference_alias
                            or (
                                min(len(ingredient_alias), len(reference_alias)) >= 3
                                and (
                                    ingredient_alias.startswith(reference_alias)
                                    or reference_alias.startswith(ingredient_alias)
                                )
                            )
                        ]
                        if matched_aliases:
                            score = max(
                                min(len(left), len(right))
                                for left, right in matched_aliases
                            )
                            matches.append((score, category))
                    if matches:
                        classification = max(matches)[1]
                        classification_lines.append(
                            f"{ingredient}：{classification}"
                        )

        if current:
            current["配合内容"] = "\n".join(composition)
            current["分類・使用部位"] = "\n".join(classification_lines)
            parsed_entries.append(current)

        entries = [
            entry for entry in parsed_entries
            if entry.get("配合名") and entry.get("配合内容")
        ]
        if not entries:
            return [], [], ""

        fieldnames = [
            "配合名",
            "分類",
            "分量",
            "分類・使用部位",
            "配合内容",
        ]
        for entry in entries:
            entry.setdefault("分量", "")
        return fieldnames, entries, source_name
    except (FileNotFoundError, RuntimeError, ValueError, UnicodeDecodeError, csv.Error, URLError):
        return [], [], ""


def normalize_symptom_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[\s・,，、/／()（）]+", "", normalized)


def symptom_match_terms(value: str) -> set[str]:
    return {
        normalize_symptom_text(term)
        for term in re.split(r"[\s・,，、/／()（）]+", value)
        if term
    }


def find_related_wellness_entries(
    symptom_name: str,
    wellness_entries: list[dict[str, str]],
    limit: int = 3,
) -> list[dict[str, str]]:
    symptom_terms = symptom_match_terms(symptom_name)
    if not symptom_terms:
        return []

    matches = []
    for entry in wellness_entries:
        concern_terms = symptom_match_terms(entry["対象の悩み・体質"])
        overlap = symptom_terms.intersection(concern_terms)
        if overlap:
            matches.append((len(overlap), entry))

    matches.sort(key=lambda match: match[0], reverse=True)
    return [entry for _, entry in matches[:limit]]


def find_related_recipes(
    symptom_name: str,
    recipes: list[dict[str, str]],
    limit: int = 3,
) -> list[dict[str, str]]:
    symptom_core = re.split(r"[（(]", symptom_name, maxsplit=1)[0]
    symptom_terms = symptom_match_terms(symptom_core)
    if not symptom_terms:
        return []

    matches: list[dict[str, str]] = []
    for recipe in recipes:
        symptom_text = recipe.get("この症状で悩んでいる人におすすめ！", "")
        candidate_values = [
            value.strip()
            for value in re.split(r"[、,，]", symptom_text)
            if value.strip()
        ]
        for candidate in candidate_values:
            if symptom_terms.intersection(symptom_match_terms(candidate)):
                matches.append(recipe)
                break

    unique_matches = []
    seen: set[str] = set()
    for recipe in matches:
        recipe_name = recipe.get("レシピ名", "")
        if recipe_name and recipe_name not in seen:
            seen.add(recipe_name)
            unique_matches.append(recipe)
        if len(unique_matches) >= limit:
            break
    return unique_matches


def matches_query(ingredient: dict[str, str], query: str) -> bool:
    terms = [
        term
        for term in re.split(r"[\s、，,]+", query.casefold())
        if term
    ]
    if not terms:
        return True

    searchable_text = " ".join(ingredient.get(field, "") for field in SEARCH_FIELDS).casefold()
    return all(term in searchable_text for term in terms)


def find_recommended_ingredient(
    recommendation: str, ingredients: list[dict[str, str]]
) -> dict[str, str] | None:
    ingredient_aliases = {
        "棗": ("なつめ", "ナツメ", "大棗"),
        "タマネギ": ("玉ねぎ", "玉葱"),
        "シソ": ("紫蘇", "大葉"),
        "ユリ根": ("ゆり根", "百合根", "百合"),
        "カボチャ": ("かぼちゃ", "南瓜"),
        "サツマイモ": ("さつまいも", "薩摩芋", "甘薯"),
        "キュウリ": ("きゅうり", "胡瓜"),
        "カブ": ("かぶ", "蕪"),
        "青魚（サバ・サンマ）": ("サバ",),
    }

    def normalize(value: str) -> str:
        normalized = unicodedata.normalize("NFKC", value).casefold()
        return "".join(
            chr(ord(character) - 0x60)
            if "\u30a1" <= character <= "\u30f6"
            else character
            for character in normalized
            if not character.isspace() and character not in "・,，、/／()（）"
        )

    normalized_recommendation = normalize(recommendation)
    normalized_aliases = {
        normalize(alias)
        for alias in ingredient_aliases.get(recommendation.strip(), ())
    }
    recommendation_terms = {normalized_recommendation, *normalized_aliases}
    exact_name_matches = []
    keyword_matches = []

    for ingredient in ingredients:
        name = ingredient.get("食材名", "").strip()
        primary_name = re.split(r"[（(]", name, maxsplit=1)[0].strip()
        normalized_name = normalize(name)
        normalized_primary_name = normalize(primary_name)
        if recommendation_terms.intersection((normalized_name, normalized_primary_name)):
            exact_name_matches.append(ingredient)
            continue

        searchable_terms = re.split(
            r"[\s・,，、/／()（）]+",
            " ".join((name, ingredient.get("検索用キーワード", ""))),
        )
        if any(
            normalize(term) in recommendation_terms
            for term in searchable_terms
            if term
        ):
            keyword_matches.append(ingredient)

    if exact_name_matches:
        return exact_name_matches[0]
    return keyword_matches[0] if keyword_matches else None


def clear_search() -> None:
    st.session_state["query_input"] = ""
    st.session_state["result_category_input"] = "すべて"
    st.session_state["submitted_query"] = ""
    st.session_state["search_results_open"] = False
    st.session_state["result_page"] = 1
    st.session_state["selected_ingredient_id"] = ""


def navigate_to_page(page: str) -> None:
    st.query_params["page"] = page


def reset_results_for_category() -> None:
    st.session_state["result_page"] = 1
    st.session_state["selected_ingredient_id"] = ""


def change_page(step: int) -> None:
    page_count = st.session_state.get("result_page_count", 1)
    current_page = st.session_state.get("result_page", 1)
    st.session_state["result_page"] = min(max(current_page + step, 1), page_count)
    st.session_state["selected_ingredient_id"] = ""


def select_ingredient(ingredient_id: str) -> None:
    st.session_state["selected_ingredient_id"] = ingredient_id


def clear_selected_ingredient() -> None:
    st.session_state["selected_ingredient_id"] = ""


def close_search_results_dialog() -> None:
    st.session_state["search_results_open"] = False


def toggle_favorite(ingredient_id: str) -> None:
    favorites = st.session_state.setdefault("favorite_ingredient_ids", set())
    if ingredient_id in favorites:
        favorites.remove(ingredient_id)
    else:
        favorites.add(ingredient_id)


def show_ingredient_details(ingredient: dict[str, str]) -> None:
    with st.container(border=True, key="ingredient-detail-card"):
        title_col, favorite_col = st.columns([4, 1])
        with title_col:
            st.markdown(f"### {ingredient['食材名']}")
        with favorite_col:
            ingredient_id = ingredient["食材ID"]
            is_favorite = ingredient_id in st.session_state.setdefault(
                "favorite_ingredient_ids", set()
            )
            st.button(
                "★ お気に入り" if is_favorite else "☆ お気に入り",
                key=f"favorite-toggle-{ingredient_id}",
                type="primary" if is_favorite else "secondary",
                on_click=toggle_favorite,
                args=(ingredient_id,),
                use_container_width=True,
                help="お気に入りを追加または解除",
            )
        eastern_tab, recipe_tab, calories_tab, nutrition_tab = st.tabs(
            ["東洋医学・薬膳", "レシピ", "カロリー", "栄養学"]
        )

        with eastern_tab:
            for label, key in (
                ("薬膳効能", "薬膳効能"),
                ("薬膳効能・作用", "薬膳効能・作用"),
                ("相性の良い証・体調", "相性の良い証・体調"),
            ):
                value = ingredient.get(key, "").strip()
                if value:
                    st.markdown(f"**{label}**")
                    st.write(value)

            avoid = ingredient.get("避けたほうがよい体質・証", "").strip()
            if avoid:
                st.warning(f"**避けたほうがよい体質・証**\n\n{avoid}")

            st.caption(
                f"五味：{ingredient['五味']} ｜ 五性：{ingredient['五性']} ｜ 帰経：{ingredient['帰経']}"
            )
            st.markdown("**おすすめの症状**")
            st.write(ingredient["おすすめの症状・不調"])

        with recipe_tab:
            for label, key in (
                ("注意点・摂取のコツ", "注意点・摂取のコツ"),
                ("食べ合わせ・摂取時の注意点", "食べ合わせ・摂取時の注意点"),
            ):
                value = ingredient.get(key, "").strip()
                if value:
                    st.warning(f"**{label}**\n\n{value}")

            for label, key in (
                ("備考・料理例", "備考・料理例"),
                ("おすすめの組み合わせ・スパイス", "おすすめの組み合わせ・スパイス"),
            ):
                value = ingredient.get(key, "").strip()
                if value:
                    st.markdown(f"**{label}**")
                    st.write(value)

        with calories_tab:
            st.caption("１００グラムあたりのカロリー・PFCバランスです。")
            calorie_fields = (
                ("カロリー", "カロリー(kcal)", "kcal"),
                ("タンパク質", "タンパク質(g)", "g"),
                ("脂質", "脂質(g)", "g"),
                ("炭水化物", "炭水化物(g)", "g"),
            )
            with st.container(key="calorie-metrics"):
                for row_start in range(0, len(calorie_fields), 2):
                    metric_columns = st.columns(2)
                    for column, (label, key, unit) in zip(
                        metric_columns,
                        calorie_fields[row_start : row_start + 2],
                    ):
                        value = ingredient.get(key, "").strip()
                        column.metric(
                            label,
                            f"{value} {unit}" if value else "記載なし",
                        )
            basis = ingredient.get("数値の基準・補足", "").strip()
            if basis:
                st.caption(f"基準・補足：{basis}")

        with nutrition_tab:
            for label, key in (
                ("薬膳効能", "薬膳効能"),
                ("主な栄養素（100gあたり）", "主な栄養素(100gあたり)"),
                ("栄養学で期待される効果", "栄養学で期待される効果・効能"),
            ):
                value = ingredient.get(key, "").strip()
                if value:
                    st.markdown(f"**{label}**")
                    st.write(value)
            st.caption(
                "栄養素や期待される効果は一般的な情報であり、診断・治療の代わりにはなりません。"
            )


@st.dialog("食材の詳細")
def show_ingredient_dialog(ingredient: dict[str, str]) -> None:
    show_ingredient_details(ingredient)


@st.dialog("薬膳レシピ", width="large")
def show_recipe_dialog(recipe: dict[str, str]) -> None:
    st.markdown(f"### {recipe['レシピ名']}")
    st.caption(f"{recipe['分類']}・{recipe['調理時間・調理法']}")
    st.markdown(f"**主な薬膳食材：** {recipe['主な薬膳食材']}")
    st.markdown(f"**主な効能：** {recipe['主な効能']}")
    st.markdown("**材料**")
    st.write(recipe["材料"])
    st.markdown("**作り方**")
    st.write(recipe["作り方"])
    st.markdown(f"**ポイント：** {recipe['ポイント']}")
    st.caption(
        "おすすめの人："
        f"{recipe['この症状で悩んでいる人におすすめ！']}"
    )


def get_first_field_value(
    entry: dict[str, str],
    candidates: tuple[str, ...],
    fallback: str = "",
) -> str:
    for field in candidates:
        value = (entry.get(field) or "").strip()
        if value:
            return value
    return fallback


@st.dialog("ハーブ・スパイス配合", width="large")
def show_herb_spice_dialog(
    blend: dict[str, str],
    fieldnames: list[str],
) -> None:
    title = get_first_field_value(
        blend,
        ("配合名", "ブレンド名", "ハーブ・スパイス名", "名称"),
        "配合詳細",
    )
    st.markdown(f"### {title}")
    classification = (blend.get("分類・使用部位") or "").splitlines()
    if classification:
        st.markdown("**分類・使用部位**")
        for item in classification:
            st.markdown(f"- {item}")
    if "配合内容" in fieldnames:
        st.markdown("**スパイス配合量**")
        ingredients = (blend.get("配合内容") or "").splitlines()
        for ingredient in ingredients:
            st.markdown(f"- {ingredient}")


@st.dialog(
    "食材の検索結果",
    width="large",
    on_dismiss=close_search_results_dialog,
)
def show_search_results_dialog(
    ingredients: list[dict[str, str]],
    query: str,
    categories: list[str],
) -> None:
    st.markdown(f"**検索した食材：** {query.strip() or 'すべて'}")
    selected_category = st.selectbox(
        "分類で絞り込む",
        ["すべて", *categories],
        key="result_category_input",
        on_change=reset_results_for_category,
    )
    filtered = [
        item for item in ingredients
        if matches_query(item, query)
        and (
            selected_category == "すべて"
            or item["分類"] == selected_category
        )
    ]
    st.write(f"該当する食材：**{len(filtered)}件**")

    selected_ingredient_id = st.session_state.get("selected_ingredient_id", "")
    detail = (
        filtered[0]
        if len(filtered) == 1
        else next(
            (item for item in filtered if item["食材ID"] == selected_ingredient_id),
            None,
        )
    )
    if detail:
        if len(filtered) > 1:
            st.button(
                "検索結果に戻る",
                key="back-to-search-results",
                on_click=clear_selected_ingredient,
            )
        show_ingredient_details(detail)
    elif not filtered:
        st.info("該当する食材が見つかりませんでした。別の食材名で検索してください。")
    else:
        page_count = (len(filtered) + PAGE_SIZE - 1) // PAGE_SIZE
        st.session_state["result_page_count"] = page_count
        page = min(st.session_state.get("result_page", 1), page_count)
        st.session_state["result_page"] = page
        start = (page - 1) * PAGE_SIZE
        page_ingredients = filtered[start : start + PAGE_SIZE]
        with st.container(key="ingredient-results"):
            for row_start in range(0, len(page_ingredients), RESULT_COLUMNS):
                columns = st.columns(RESULT_COLUMNS)
                for column, ingredient in zip(
                    columns, page_ingredients[row_start : row_start + RESULT_COLUMNS]
                ):
                    with column:
                        st.button(
                            ingredient["食材名"],
                            key=f"ingredient-{ingredient['食材ID']}",
                            type="secondary",
                            on_click=select_ingredient,
                            args=(ingredient["食材ID"],),
                            help="クリックして食材の詳細を表示",
                        )

        if page_count > 1:
            previous_col, page_col, next_col = st.columns([1, 2, 1])
            with previous_col:
                st.button(
                    "前へ",
                    key="previous-page",
                    disabled=page == 1,
                    on_click=change_page,
                    args=(-1,),
                    use_container_width=True,
                )
            with page_col:
                st.markdown(
                    f"<div style='text-align:center;padding:.5rem'>"
                    f"{page} / {page_count} ページ</div>",
                    unsafe_allow_html=True,
                )
            with next_col:
                st.button(
                    "次へ",
                    key="next-page",
                    disabled=page == page_count,
                    on_click=change_page,
                    args=(1,),
                    type="primary",
                    use_container_width=True,
                )

    st.divider()
    st.caption(
        "掲載内容は伝統的な薬膳の考え方に基づく食材選びの参考情報で、"
        "病気の診断・治療を目的としたものではありません。治療中の方、妊娠中の方、"
        "アレルギーや持病のある方は、医師・薬剤師などの専門家にご相談ください。"
    )


st.set_page_config(
    page_title="わさびの薬膳辞書",
    page_icon="🌿",
    layout="centered",
    initial_sidebar_state="collapsed",
)
st.markdown(
    """
    <style>
    :root {
        --wasabi-ink: #263a2d;
        --wasabi-green: #42634a;
        --wasabi-leaf: #73885b;
        --wasabi-paper: #f7f6ef;
        --wasabi-line: #e4e6d9;
    }
    .stApp {
        background:
            radial-gradient(ellipse at 92% 2%, rgba(216, 225, 198, .32), transparent 28rem),
            var(--wasabi-paper);
        color: var(--wasabi-ink);
        --text-color: var(--wasabi-ink);
        color-scheme: light;
    }
    [data-testid="stHeader"] { background: rgba(247, 246, 239, 0.9); }
    [data-testid="collapsedControl"] { display: none; }
    section.main > div {
        max-width: 720px;
        padding-top: .75rem;
        padding-bottom: 2rem;
    }
    div[data-testid="stTabs"] button[data-baseweb="tab"] {
        border-radius: 10px 10px 0 0;
        font-weight: 600;
    }
    div[data-testid="stTabs"] button[data-baseweb="tab"],
    div[data-testid="stTabs"] button[data-baseweb="tab"] * {
        color: var(--wasabi-green) !important;
        -webkit-text-fill-color: var(--wasabi-green) !important;
        background-color: #edf1e5 !important;
    }
    div[data-testid="stTabs"] button[data-baseweb="tab"][aria-selected="true"],
    div[data-testid="stTabs"] button[data-baseweb="tab"][aria-selected="true"] * {
        color: #fff !important;
        -webkit-text-fill-color: #fff !important;
        background-color: var(--wasabi-green) !important;
    }
    .st-key-ingredient-detail-card div[data-testid="stTabs"] [role="tablist"] button[data-baseweb="tab"] {
        border: 1px solid #e4e6d9 !important;
        border-radius: 10px !important;
    }
    .st-key-ingredient-detail-card div[data-testid="stTabs"] [role="tablist"] button[data-baseweb="tab"]:nth-child(3),
    .st-key-ingredient-detail-card div[data-testid="stTabs"] [role="tablist"] button[data-baseweb="tab"]:nth-child(3) * {
        color: #854b5d !important;
        -webkit-text-fill-color: #854b5d !important;
        background-color: #fff1f4 !important;
    }
    .st-key-ingredient-detail-card div[data-testid="stTabs"] [role="tablist"] button[data-baseweb="tab"]:nth-child(3)[aria-selected="true"],
    .st-key-ingredient-detail-card div[data-testid="stTabs"] [role="tablist"] button[data-baseweb="tab"]:nth-child(3)[aria-selected="true"] * {
        color: #73364b !important;
        -webkit-text-fill-color: #73364b !important;
        background-color: #f5d6df !important;
        border-color: #e8bbc9 !important;
    }
    .st-key-ingredient-detail-card div[data-testid="stTabs"] [role="tablist"] button[data-baseweb="tab"]:nth-child(4),
    .st-key-ingredient-detail-card div[data-testid="stTabs"] [role="tablist"] button[data-baseweb="tab"]:nth-child(4) * {
        color: #42677b !important;
        -webkit-text-fill-color: #42677b !important;
        background-color: #eef7fc !important;
    }
    .st-key-ingredient-detail-card div[data-testid="stTabs"] [role="tablist"] button[data-baseweb="tab"]:nth-child(4)[aria-selected="true"],
    .st-key-ingredient-detail-card div[data-testid="stTabs"] [role="tablist"] button[data-baseweb="tab"]:nth-child(4)[aria-selected="true"] * {
        color: #315a70 !important;
        -webkit-text-fill-color: #315a70 !important;
        background-color: #d9edf7 !important;
        border-color: #bfdce9 !important;
    }
    .brand-header {
        position: relative;
        overflow: hidden;
        margin: .5rem 0 1.5rem;
        padding: 1.7rem 2rem;
        border: 1px solid #e1e5d7;
        border-radius: 20px;
        background: linear-gradient(115deg, #edf1e5 0%, #f8f5e9 70%, #f1ead8 100%);
    }
    .brand-eyebrow {
        margin: 0 0 .45rem;
        color: var(--wasabi-leaf);
        font-size: .76rem;
        font-weight: 700;
        letter-spacing: .16em;
    }
    .brand-header h1 {
        margin: 0;
        color: var(--wasabi-ink);
        font-family: "Yu Mincho", "Hiragino Mincho ProN", serif;
        font-size: clamp(1.7rem, 4vw, 2.35rem);
        letter-spacing: .04em;
    }
    .brand-header p {
        margin: .55rem 0 0;
        color: #5b6d5e;
        font-size: .94rem;
    }
    .stMarkdown a {
        color: var(--wasabi-green);
        text-decoration-color: #9baa84;
        text-underline-offset: .18em;
    }
    .stMarkdown a:hover {
        color: var(--wasabi-ink);
        text-decoration-color: var(--wasabi-ink);
    }
    div[data-testid="stForm"] {
        padding: 1.2rem 1.35rem .8rem;
        border: 1px solid var(--wasabi-line);
        border-radius: 18px;
        background: #fff !important;
        box-shadow: 0 8px 26px rgba(48, 62, 42, .045);
    }
    div[data-testid="stForm"] h4 {
        color: var(--wasabi-green);
        letter-spacing: .04em;
    }
    div[data-testid="stTextInput"] input,
    div[data-testid="stSelectbox"] [data-baseweb="select"] > div {
        border-color: #d7ddce;
        border-radius: 10px;
        background-color: #fff !important;
    }
    div[data-testid="stTextInput"] [data-baseweb="input"],
    div[data-testid="stTextInput"] [data-baseweb="base-input"],
    div[data-testid="stTextInput"] input,
    div[data-testid="stTextInput"] input:focus,
    div[data-testid="stTextInput"] input:active,
    div[data-testid="stSelectbox"] [data-baseweb="select"],
    div[data-testid="stSelectbox"] [data-baseweb="select"] * {
        background: #fff !important;
        color-scheme: light;
    }
    div[data-testid="stTextInput"] input:-webkit-autofill,
    div[data-testid="stTextInput"] input:-webkit-autofill:hover,
    div[data-testid="stTextInput"] input:-webkit-autofill:focus,
    div[data-testid="stTextInput"] input:-webkit-autofill:active {
        -webkit-box-shadow: 0 0 0 1000px #fff inset !important;
        -webkit-text-fill-color: #263a2d !important;
    }
    div[data-testid="stTextInput"] input,
    div[data-testid="stTextInput"] input::placeholder,
    div[data-testid="stSelectbox"] [data-baseweb="select"],
    div[data-testid="stSelectbox"] [data-baseweb="select"] input,
    div[data-testid="stSelectbox"] [data-baseweb="select"] [class*="singleValue"],
    div[data-testid="stSelectbox"] [data-baseweb="select"] [class*="placeholder"],
    [data-baseweb="popover"] [role="option"] {
        color: #263a2d !important;
        -webkit-text-fill-color: #263a2d !important;
    }
    div[data-testid="stTextInput"] input::placeholder,
    div[data-testid="stSelectbox"] [data-baseweb="select"] [class*="placeholder"] {
        color: #6a7569 !important;
        -webkit-text-fill-color: #6a7569 !important;
        opacity: 1;
    }
    [data-baseweb="popover"],
    [data-baseweb="popover"] [role="listbox"] {
        background: #fff !important;
        color-scheme: light;
    }
    [data-baseweb="popover"] [role="option"]:hover,
    [data-baseweb="popover"] [role="option"][aria-selected="true"] {
        background: #edf1e5 !important;
    }
    [data-baseweb="popover"] [role="option"] {
        height: auto !important;
        min-height: 2.5rem;
        white-space: normal !important;
        overflow-wrap: anywhere;
        line-height: 1.4;
    }
    div[data-testid="stForm"] button[kind="primary"] {
        background: var(--wasabi-green) !important;
        border: 1px solid var(--wasabi-green) !important;
    }
    div[data-testid="stForm"] button[kind="primary"]:hover {
        background: #324d39 !important;
        border-color: #324d39 !important;
    }
    div[data-testid="stForm"] button[kind="secondary"] {
        background-color: #f0f1e9 !important;
        color: var(--wasabi-ink) !important;
        border: 1px solid #d5dacb !important;
    }
    div[data-testid="stForm"] button[kind="secondary"]:hover {
        background-color: #e4e9dc !important;
        color: #1c2d20 !important;
        border-color: #aab79a !important;
    }
    div[data-testid="stForm"] button[kind="secondary"] p { color: var(--wasabi-ink) !important; }
    div[data-testid="stForm"] button[kind="secondary"]:hover p { color: #1c2d20 !important; }
    div[data-testid="stDialog"] [role="dialog"] {
        border: 1px solid var(--wasabi-line) !important;
        border-radius: 18px !important;
        background: var(--wasabi-paper) !important;
        color: var(--wasabi-ink) !important;
    }
    div[data-testid="stDialog"] [role="dialog"] [data-testid="stMarkdownContainer"],
    div[data-testid="stDialog"] [role="dialog"] h1,
    div[data-testid="stDialog"] [role="dialog"] h2,
    div[data-testid="stDialog"] [role="dialog"] h3 {
        color: var(--wasabi-ink) !important;
        -webkit-text-fill-color: var(--wasabi-ink) !important;
    }
    h3 { color: var(--wasabi-ink); }
    div[data-testid="stSelectbox"] label,
    div[data-testid="stTextInput"] label { color: #526553; }
    [data-testid="stCaptionContainer"] {
        color: #657365;
        line-height: 1.7;
    }
    .stMarkdown p {
        line-height: 1.75;
        overflow-wrap: anywhere;
    }
    .st-key-ingredient-detail-card {
        padding: 1rem;
        border: 1px solid #c7d8bd !important;
        border-radius: 18px !important;
        background: #e8f2e3 !important;
    }
    [data-testid="stVerticalBlockBorderWrapper"]:has(.st-key-ingredient-detail-card) {
        border: 1px solid #c7d8bd !important;
        border-radius: 18px !important;
        background: #e8f2e3 !important;
    }
    .st-key-ingredient-detail-card [data-testid="stMarkdownContainer"],
    .st-key-ingredient-detail-card [data-testid="stCaptionContainer"],
    .st-key-ingredient-detail-card [data-testid="stMetricLabel"],
    .st-key-ingredient-detail-card [data-testid="stMetricValue"] {
        color: #111 !important;
        -webkit-text-fill-color: #111 !important;
    }
    .st-key-ingredient-detail-card strong {
        color: #111 !important;
        font-size: 1.02em;
        font-weight: 800;
        -webkit-text-fill-color: #111 !important;
    }
    .st-key-ingredient-results button[kind="secondary"] {
        background: #e8f2e3 !important;
        color: #111 !important;
        border: 1px solid #c7d8bd !important;
        border-radius: 12px !important;
        justify-content: flex-start;
        min-height: 3rem;
        padding: .6rem .8rem !important;
        box-shadow: 0 2px 8px rgba(48, 62, 42, .05) !important;
        cursor: pointer;
    }
    .st-key-ingredient-results button[kind="secondary"] p {
        color: #111 !important;
        -webkit-text-fill-color: #111 !important;
        text-decoration: none;
        font-weight: 700;
    }
    .st-key-ingredient-results button[kind="secondary"]:hover p {
        color: #111 !important;
        -webkit-text-fill-color: #111 !important;
    }
    .st-key-ingredient-results button[kind="secondary"]:focus-visible {
        outline: 2px solid #73885b !important;
        outline-offset: 2px;
    }
    .st-key-advice-food-links button[kind="secondary"],
    .st-key-daily-wellness-food-links button[kind="secondary"],
    .st-key-related-wellness-food-links button[kind="secondary"],
    .st-key-advice-recipe-links button[kind="secondary"] {
        min-height: 0;
        padding: 0 !important;
        color: var(--wasabi-green) !important;
        background: transparent !important;
        background-color: transparent !important;
        border: none !important;
        box-shadow: none !important;
        justify-content: flex-start;
    }
    .st-key-advice-food-links button[kind="secondary"] p,
    .st-key-daily-wellness-food-links button[kind="secondary"] p,
    .st-key-related-wellness-food-links button[kind="secondary"] p,
    .st-key-advice-recipe-links button[kind="secondary"] p {
        color: var(--wasabi-green) !important;
        -webkit-text-fill-color: var(--wasabi-green) !important;
        text-decoration: underline;
        text-underline-offset: 0.15em;
        font-weight: 600;
    }
    .st-key-advice-food-links button[kind="secondary"]:hover p,
    .st-key-daily-wellness-food-links button[kind="secondary"]:hover p,
    .st-key-related-wellness-food-links button[kind="secondary"]:hover p,
    .st-key-advice-recipe-links button[kind="secondary"]:hover p {
        color: var(--wasabi-ink) !important;
        -webkit-text-fill-color: var(--wasabi-ink) !important;
    }
    .st-key-shuffle_daily_wellness button {
        width: fit-content !important;
        min-width: max-content !important;
        padding: .35rem .65rem !important;
        color: #000 !important;
        background: #fff4bf !important;
        border: 1px solid #000 !important;
        box-shadow: none !important;
    }
    .st-key-shuffle_daily_wellness button p {
        color: #000 !important;
        -webkit-text-fill-color: #000 !important;
    }
    .st-key-shuffle_daily_wellness button:hover {
        background: #ffed99 !important;
        border-color: #000 !important;
    }
    .st-key-daily-wellness-heading [data-testid="stHorizontalBlock"] {
        display: grid !important;
        grid-template-columns: max-content max-content;
        align-items: center;
        justify-content: flex-start;
        gap: .5rem;
    }
    .st-key-daily-wellness-heading [data-testid="stColumn"] {
        flex: none !important;
        width: auto !important;
    }
    .st-key-daily-wellness-heading h4 {
        display: inline-block;
        margin: 0;
        white-space: nowrap;
    }
    .st-key-recipe-category-buttons button,
    .st-key-recipe-name-buttons button {
        width: fit-content !important;
        min-width: 0 !important;
        padding: .35rem .7rem !important;
        color: #2463a6 !important;
        background: transparent !important;
        border: 1px solid #2463a6 !important;
        box-shadow: none !important;
    }
    .st-key-recipe-category-buttons button p,
    .st-key-recipe-name-buttons button p {
        color: #2463a6 !important;
        -webkit-text-fill-color: #2463a6 !important;
    }
    .st-key-recipe-category-buttons button:hover,
    .st-key-recipe-name-buttons button:hover {
        background: transparent !important;
        border-color: #174b84 !important;
    }
    .st-key-recipe-category-buttons button:hover p,
    .st-key-recipe-name-buttons button:hover p {
        color: #174b84 !important;
        -webkit-text-fill-color: #174b84 !important;
    }
    .st-key-clear-search-button button {
        color: #000 !important;
        background: #eeeeee !important;
        border-color: #b8b8b8 !important;
    }
    .st-key-clear-search-button button p {
        color: #000 !important;
        -webkit-text-fill-color: #000 !important;
    }
    .st-key-clear-search-button button:hover {
        background: #e2e2e2 !important;
        border-color: #999 !important;
    }
    .st-key-advice-food-links button[kind="secondary"]:focus-visible {
        outline: 2px solid var(--wasabi-leaf) !important;
        outline-offset: 2px;
    }
    .st-key-advice-food-links [data-testid="stHorizontalBlock"] {
        gap: 0.5rem;
    }
    @media (max-width: 900px) {
        .st-key-ingredient-results [data-testid="stHorizontalBlock"] {
            flex-wrap: wrap;
        }
        .st-key-ingredient-results [data-testid="stColumn"] {
            flex: 1 1 30% !important;
            min-width: 30% !important;
        }
    }
    @media (max-width: 560px) {
        html, body, .stApp {
            overflow-x: hidden;
        }
        section.main > div {
            width: 100%;
            max-width: 100%;
        }
        [data-testid="stAppViewContainer"] {
            padding-left: 0;
            padding-right: 0;
        }
        section.main > div {
            padding: .4rem .7rem 1.5rem;
        }
        .stMarkdown, .stCaption, .stText {
            overflow-wrap: anywhere;
        }
        h1, h2, h3, h4, h5, h6 {
            line-height: 1.35;
        }
        button[kind],
        button {
            touch-action: manipulation;
        }
        [data-testid="stForm"] [data-testid="stHorizontalBlock"],
        [data-testid="stDialog"] [data-testid="stHorizontalBlock"] {
            gap: .5rem;
        }
        [data-testid="stForm"] [data-testid="stColumn"],
        [data-testid="stDialog"] [data-testid="stColumn"] {
            min-width: 0;
        }
        [role="radiogroup"] {
            width: 100%;
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: .35rem;
        }
        [role="radiogroup"] label {
            min-height: 2.8rem;
            justify-content: center;
        }
        .st-key-recipe-category-buttons [data-testid="stHorizontalBlock"] {
            display: grid !important;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: .5rem;
        }
        .st-key-recipe-category-buttons [data-testid="stColumn"] {
            flex: none !important;
            width: auto !important;
            min-width: 0 !important;
        }
        .st-key-recipe-category-buttons button {
            width: 100% !important;
            min-height: 2.8rem;
            padding: .35rem .25rem !important;
        }
        .st-key-recipe-category-buttons button p {
            white-space: normal;
            overflow-wrap: anywhere;
            text-align: center;
            font-size: .82rem;
        }
        .brand-header {
            margin: .2rem 0 1rem;
            padding: 1.15rem 1rem;
            border-radius: 14px;
        }
        .brand-header h1 {
            font-size: 1.45rem;
        }
        .st-key-ingredient-detail-card {
            padding: .8rem;
            border-radius: 15px !important;
        }
        div[data-testid="stTabs"] [role="tablist"] {
            flex-wrap: nowrap;
            gap: .3rem;
            overflow-x: auto;
            overscroll-behavior-x: contain;
            scrollbar-width: thin;
        }
        div[data-testid="stTabs"] button[data-baseweb="tab"] {
            flex: 0 0 auto;
            min-width: max-content;
            height: auto;
            min-height: 2.8rem;
            padding: .5rem .75rem;
            white-space: nowrap;
            font-size: .86rem;
        }
        div[data-testid="stForm"] {
            padding: 1rem .85rem .7rem;
            border-radius: 15px;
        }
        div[data-testid="stTextInput"] input,
        div[data-testid="stSelectbox"] [data-baseweb="select"] > div {
            min-height: 2.8rem;
            font-size: 16px;
        }
        div[data-testid="stForm"] button,
        [data-testid="stDialog"] button {
            min-height: 2.8rem;
        }
        .st-key-shuffle_daily_wellness button {
            min-height: 2.8rem;
            padding: .35rem .65rem !important;
        }
        .st-key-ingredient-results [data-testid="stHorizontalBlock"] {
            flex-wrap: wrap;
        }
        .st-key-ingredient-results [data-testid="stColumn"] {
            flex: 1 1 100% !important;
            min-width: 100% !important;
        }
        .st-key-ingredient-results button[kind="secondary"] {
            padding: .45rem .8rem !important;
        }
        .st-key-calorie-metrics [data-testid="stHorizontalBlock"] {
            flex-wrap: wrap;
            gap: .5rem;
        }
        .st-key-calorie-metrics [data-testid="stColumn"] {
            flex: 1 1 calc(50% - .5rem) !important;
            min-width: calc(50% - .5rem) !important;
        }
        .st-key-calorie-metrics [data-testid="stMetric"] {
            min-height: 5.2rem;
            padding: .7rem;
            border: 1px solid var(--wasabi-line);
            border-radius: 12px;
            background: #fff !important;
        }
        .st-key-calorie-metrics [data-testid="stMetricValue"],
        .st-key-calorie-metrics [data-testid="stMetricValue"] *,
        .st-key-calorie-metrics [data-testid="stMetricLabel"],
        .st-key-calorie-metrics [data-testid="stMetricLabel"] * {
            color: var(--wasabi-ink) !important;
            -webkit-text-fill-color: var(--wasabi-ink) !important;
        }
        .st-key-calorie-metrics [data-testid="stMetricValue"] {
            font-size: 1.35rem;
            font-weight: 700;
        }
        .st-key-wellness-filters [data-testid="stHorizontalBlock"] {
            flex-wrap: wrap;
        }
        .st-key-wellness-filters [data-testid="stColumn"] {
            flex: 1 1 100% !important;
            min-width: 100% !important;
        }
        .st-key-advice-food-links [data-testid="stHorizontalBlock"] {
            flex-wrap: wrap;
            gap: .35rem;
        }
        .st-key-advice-food-links [data-testid="stColumn"] {
            flex: 1 1 45% !important;
            min-width: 45% !important;
        }
        .st-key-daily-wellness-food-links [data-testid="stHorizontalBlock"],
        .st-key-advice-food-links [data-testid="stHorizontalBlock"],
        .st-key-related-wellness-food-links [data-testid="stHorizontalBlock"] {
            display: grid !important;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: .35rem;
        }
        .st-key-daily-wellness-food-links [data-testid="stColumn"],
        .st-key-advice-food-links [data-testid="stColumn"],
        .st-key-related-wellness-food-links [data-testid="stColumn"] {
            flex: none !important;
            width: auto !important;
            min-width: 0 !important;
        }
        .st-key-recipe-name-buttons [data-testid="stColumn"] {
            width: 100% !important;
        }
        .st-key-recipe-name-buttons button {
            width: 100% !important;
            min-height: 2.8rem;
        }
        .st-key-advice-food-links button,
        .st-key-daily-wellness-food-links button,
        .st-key-related-wellness-food-links button,
        .st-key-advice-recipe-links button {
            min-height: 2.8rem;
            padding: .35rem .25rem !important;
        }
        div[data-testid="stExpander"] {
            border-radius: 13px;
            background: rgba(255, 255, 252, .72);
        }
        div[data-testid="stDialog"] [role="dialog"] {
            width: calc(100vw - 1rem);
            max-width: calc(100vw - 1rem);
            border-radius: 16px;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

try:
    ingredients = load_ingredients()
    wellness_entries, symptom_advice_entries = load_wellness_data()
    recipe_entries = load_recipe_data()
    herb_spice_fields, herb_spice_entries, herb_spice_source = load_herb_spice_data()
except (FileNotFoundError, RuntimeError, ValueError) as error:
    st.error(str(error))
    st.stop()

st.markdown(
    """
    <header class="brand-header">
      <div class="brand-eyebrow">WASABI · FOOD &amp; WELLNESS</div>
      <h1>わさびの薬膳辞書</h1>
    </header>
    """,
    unsafe_allow_html=True,
)

wellness_ids = {entry["ID"] for entry in wellness_entries}
if st.session_state.get("daily_wellness_id") not in wellness_ids:
    st.session_state["daily_wellness_id"] = random.choice(wellness_entries)["ID"]

daily_wellness = next(
    entry for entry in wellness_entries
    if entry["ID"] == st.session_state["daily_wellness_id"]
)

categories = sorted({item["分類"] for item in ingredients if item.get("分類")})
if SYMPTOM_PAGE:
    symptom_tab, wellness_tab, recipe_tab, search_tab = st.tabs([
        "症状別で探す",
        "養生・薬膳のヒント",
        "薬膳レシピ",
        "食材をさがす",
    ])
    knowledge_tab_position = 1
elif WELLNESS_PAGE:
    wellness_tab, symptom_tab, recipe_tab, search_tab = st.tabs([
        "養生・薬膳のヒント",
        "症状別で探す",
        "薬膳レシピ",
        "食材をさがす",
    ])
    knowledge_tab_position = 1
elif RECIPE_PAGE:
    recipe_tab, wellness_tab, symptom_tab, search_tab = st.tabs([
        "薬膳レシピ",
        "養生・薬膳のヒント",
        "症状別で探す",
        "食材をさがす",
    ])
    knowledge_tab_position = 1
else:
    search_tab, wellness_tab, symptom_tab, recipe_tab = st.tabs([
        "食材をさがす",
        "養生・薬膳のヒント",
        "症状別で探す",
        "薬膳レシピ",
    ])
    knowledge_tab_position = 2
st.markdown(
    f"""
    <style>
    div[data-testid="stTabs"] button[data-baseweb="tab"]:nth-of-type({knowledge_tab_position}) {{
        border: 2px solid #73885b !important;
        border-radius: 10px 10px 0 0 !important;
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

with search_tab:
    favorite_ids = st.session_state.setdefault("favorite_ingredient_ids", set())
    with st.expander(f"お気に入り（{len(favorite_ids)}件）", expanded=False):
        clicked_favorite = None
        favorite_ingredients = [
            ingredient
            for ingredient in ingredients
            if ingredient["食材ID"] in favorite_ids
        ]
        if not favorite_ingredients:
            st.caption("まだお気に入りはありません。")
        else:
            for row_start in range(0, len(favorite_ingredients), RESULT_COLUMNS):
                columns = st.columns(RESULT_COLUMNS)
                for column, ingredient in zip(
                    columns,
                    favorite_ingredients[row_start : row_start + RESULT_COLUMNS],
                ):
                    with column:
                        if st.button(
                            ingredient["食材名"],
                            key=f"favorite-result-{ingredient['食材ID']}",
                            type="secondary",
                            use_container_width=True,
                            help="クリックして食材の詳細を表示",
                        ):
                            clicked_favorite = ingredient
        if clicked_favorite:
            show_ingredient_dialog(clicked_favorite)

    st.markdown("#### 食材をさがす")
    with st.form("ingredient_search"):
        query = st.text_input(
            "食材名を入力",
            placeholder="食材名を入力（例：しょうが）",
            label_visibility="collapsed",
            help="食材名や別名から検索できます。複数の語句は空白や「、」で区切ると、すべてに一致する食材を探します。",
            key="query_input",
        )
        st.caption("食材名・別名のみを検索します。")
        search_col, clear_col = st.columns(2)
        with search_col:
            search_submitted = st.form_submit_button(
                "検索する", type="primary", use_container_width=True
            )
        with clear_col:
            with st.container(key="clear-search-button"):
                st.form_submit_button(
                    "クリア",
                    type="secondary",
                    on_click=clear_search,
                    use_container_width=True,
                )

    st.caption(
        "情報について：本サイトの内容はAIを活用して作成・整理しています。"
        "各項目の根拠資料を個別に確認できていないため、出典は記載していません。"
        "伝統的な薬膳・養生の考え方を紹介するもので、医療上の助言や診断・治療を目的とするものではありません。"
    )

    if search_submitted:
        st.session_state["submitted_query"] = query
        st.session_state["result_category_input"] = "すべて"
        st.session_state["search_results_open"] = True
        st.session_state["selected_ingredient_id"] = ""
        st.session_state["result_page"] = 1

    if st.session_state.get("search_results_open", False):
        show_search_results_dialog(
            ingredients,
            st.session_state.get("submitted_query", ""),
            categories,
        )

with recipe_tab:
    st.button(
        "← TOPへ戻る",
        key="top-return-recipe",
        on_click=navigate_to_page,
        args=("search",),
    )
    recipe_section = st.radio(
        "レシピページ",
        ["薬膳レシピ", "ハーブ・スパイス"],
        horizontal=True,
        key="recipe_section",
        label_visibility="collapsed",
    )

    if recipe_section == "薬膳レシピ":
        st.markdown("### 🍲 薬膳レシピ")

        recipe_categories = sorted({entry["分類"] for entry in recipe_entries})
        if st.session_state.get("recipe_category_filter") not in recipe_categories:
            st.session_state["recipe_category_filter"] = ""

        st.markdown("#### 分類を選ぶ")
        with st.container(key="recipe-category-buttons"):
            columns = st.columns([len(category) for category in recipe_categories])
            for index, (column, category) in enumerate(zip(columns, recipe_categories)):
                with column:
                    if st.button(
                        category,
                        key=f"recipe-category-{index}",
                        type=(
                            "primary"
                            if category == st.session_state["recipe_category_filter"]
                            else "secondary"
                        ),
                    ):
                        st.session_state["recipe_category_filter"] = category
                        st.session_state["selected_recipe_id"] = ""

        recipe_category = st.session_state["recipe_category_filter"]
        filtered_recipes = [
            entry for entry in recipe_entries
            if entry["分類"] == recipe_category
        ]
        if not recipe_category:
            st.info("分類を選ぶと、該当するレシピが表示されます。")
        else:
            st.caption(f"表示：{len(filtered_recipes)}件")
        if recipe_category and not filtered_recipes:
            st.info("この分類にレシピがありません。別の分類を選んでください。")
        if filtered_recipes:
            clicked_recipe = None
            st.markdown("#### レシピ名を選ぶ")
            with st.container(key="recipe-name-buttons"):
                for entry in filtered_recipes:
                    if st.button(
                        entry["レシピ名"],
                        key=f"recipe-name-{entry['レシピID']}",
                        type="secondary",
                    ):
                        clicked_recipe = entry
            if clicked_recipe:
                show_recipe_dialog(clicked_recipe)
    else:
        st.markdown("### 🌿 ハーブ・スパイス")
        st.write("ハーブやスパイスの配合レシピと、使う量・使い方を確認できます。")

        blend_fieldnames = list(herb_spice_fields)
        blend_entries = list(herb_spice_entries)
        uploaded_source = ""

        if not blend_entries:
            st.info("ハーブ・スパイス配合データはまだ登録されていません。")
            with st.expander("推奨するデータ項目"):
                st.markdown(
                    "- 配合名\n"
                    "- 分類\n"
                    "- ハーブ・スパイス名\n"
                    "- 配合量\n"
                    "- 使用量・使い方\n"
                    "- 用途・効能\n"
                    "- 注意点・保存方法"
                )
        else:
            st.caption(f"表示：{len(blend_entries)}件")

            clicked_blend = None
            blend_columns = st.columns(2)
            for index, blend in enumerate(blend_entries):
                title = get_first_field_value(
                    blend,
                    ("配合名", "ブレンド名", "ハーブ・スパイス名", "名称"),
                    f"配合 {index + 1}",
                )
                with blend_columns[index % 2]:
                    if st.button(
                        title,
                        key=f"herb-spice-blend-{index}",
                        type="secondary",
                        use_container_width=True,
                    ):
                        clicked_blend = blend

            if clicked_blend:
                show_herb_spice_dialog(clicked_blend, blend_fieldnames)

        source_name = uploaded_source or herb_spice_source
        if source_name:
            st.caption(f"データ元：{source_name}")

with symptom_tab:
    st.button(
        "← TOPへ戻る",
        key="top-return-symptom",
        on_click=navigate_to_page,
        args=("search",),
    )
    st.markdown("### 症状別で探す")
    st.write("気になる症状から、養生法やおすすめ食材・レシピを確認できます。")

    symptom_names = [entry["症状名"] for entry in symptom_advice_entries]
    if "symptom_advice_choice" not in st.session_state:
        st.session_state["symptom_advice_choice"] = "選択してください"
    st.caption("気になる症状を選ぶと、養生法やおすすめ食材が表示されます。")
    with st.container(key="symptom-picker"):
        selected_advice_name = st.selectbox(
            "気になる症状を選ぶ",
            ["選択してください", *symptom_names],
            key="symptom_advice_choice",
        )
        if selected_advice_name != "選択してください":
            st.markdown(f"**選択中：** {selected_advice_name}")
    if selected_advice_name != "選択してください":
        advice = next(
            entry for entry in symptom_advice_entries
            if entry["症状名"] == selected_advice_name
        )
        clicked_recommended_ingredient = None
        clicked_related_recipe = None
        with st.container(border=True):
            st.markdown(f"##### {advice['症状名']}")
            st.markdown("**東洋医学で考えられるタイプ**")
            st.write(advice["主な原因・タイプ（東洋医学）"])
            st.markdown("**養生法・アドバイス**")
            st.write(advice["養生法・アドバイス"])
            st.markdown("**おすすめの食材・生薬**")
            recommendations = [
                item.strip()
                for item in re.split(r"[,，、]", advice["おすすめの食材・生薬"])
                if item.strip()
            ]
            with st.container(key="advice-food-links"):
                for row_start in range(0, len(recommendations), 4):
                    columns = st.columns(4)
                    for column_index, recommendation in enumerate(
                        recommendations[row_start : row_start + 4]
                    ):
                        with columns[column_index]:
                            index = row_start + column_index
                            ingredient = find_recommended_ingredient(
                                recommendation, ingredients
                            )
                            if ingredient:
                                if st.button(
                                    recommendation,
                                    key=f"advice-food-{advice['症状ID']}-{index}",
                                    type="secondary",
                                    help="クリックして食材の詳細を表示",
                                    use_container_width=False,
                                ):
                                    clicked_recommended_ingredient = ingredient
                            else:
                                st.caption(f"{recommendation}（詳細なし）")

            related_recipes = find_related_recipes(selected_advice_name, recipe_entries)
            if related_recipes:
                st.markdown("**おすすめレシピ**")
                with st.container(key="advice-recipe-links"):
                    for recipe in related_recipes:
                        with st.container(border=True):
                            if st.button(
                                recipe["レシピ名"],
                                key=(
                                    f"advice-recipe-{advice['症状ID']}-"
                                    f"{recipe['レシピID']}"
                                ),
                                type="secondary",
                                help="クリックしてレシピの詳細を表示",
                            ):
                                clicked_related_recipe = recipe
                            st.caption(
                                f"{recipe['分類']}・{recipe['調理時間・調理法']}"
                            )

            st.markdown("**避けたいこと**")
            st.write(advice["避けたいこと"])
        related_wellness_entries = find_related_wellness_entries(
            selected_advice_name, wellness_entries
        )
        st.markdown("#### あわせて読みたいプチ養生")
        if related_wellness_entries:
            with st.container(key="related-wellness-food-links"):
                for row_start in range(0, len(related_wellness_entries), 2):
                    columns = st.columns(2)
                    for column_index, entry in enumerate(
                        related_wellness_entries[row_start : row_start + 2]
                    ):
                        with columns[column_index]:
                            with st.container(border=True):
                                st.markdown(f"##### {entry['タイトル']}")
                                st.caption(f"{entry['対象季節']}・{entry['分類']}")
                                st.write(entry["アドバイス本文"])
                                st.markdown("**おすすめの食材：**")
                                recommendations = [
                                    item.strip()
                                    for item in re.split(
                                        r"[,，、]", entry["おすすめの食材"]
                                    )
                                    if item.strip()
                                ]
                                for food_row_start in range(0, len(recommendations), 4):
                                    food_columns = st.columns(4)
                                    for food_index, recommendation in enumerate(
                                        recommendations[food_row_start : food_row_start + 4]
                                    ):
                                        with food_columns[food_index]:
                                            index = food_row_start + food_index
                                            ingredient = find_recommended_ingredient(
                                                recommendation, ingredients
                                            )
                                            if ingredient:
                                                if st.button(
                                                    recommendation,
                                                    key=(
                                                        f"related-wellness-food-"
                                                        f"{entry['ID']}-{index}"
                                                    ),
                                                    type="secondary",
                                                    help="クリックして食材の詳細を表示",
                                                ):
                                                    clicked_recommended_ingredient = ingredient
                                            else:
                                                st.caption(
                                                    f"{recommendation}（詳細なし）"
                                                )
                                st.caption(entry["ポイント・コツ"])
        else:
            st.info("選択した症状に関連するプチ養生はまだありません。")

        if clicked_recommended_ingredient:
            show_ingredient_dialog(clicked_recommended_ingredient)
        elif clicked_related_recipe:
            show_recipe_dialog(clicked_related_recipe)

with wellness_tab:
    st.button(
        "← TOPへ戻る",
        key="top-return-wellness",
        on_click=navigate_to_page,
        args=("search",),
    )
    st.markdown("### 🌿 養生・薬膳のヒント")
    st.write("毎日の暮らしに取り入れやすい、東洋医学と薬膳の基本をまとめました。")

    clicked_daily_ingredient = None
    with st.container(border=True):
        with st.container(key="daily-wellness-heading"):
            title_col, shuffle_col = st.columns(2)
            with title_col:
                st.markdown("#### 今日のプチ養生")
            with shuffle_col:
                if st.button("シャッフル", key="shuffle_daily_wellness"):
                    alternatives = [
                        entry for entry in wellness_entries
                        if entry["ID"] != daily_wellness["ID"]
                    ]
                    if alternatives:
                        daily_wellness = random.choice(alternatives)
                        st.session_state["daily_wellness_id"] = daily_wellness["ID"]

        st.markdown(f"**{daily_wellness['タイトル']}**")
        st.write(daily_wellness["アドバイス本文"])
        st.markdown("**おすすめの食材：**")
        recommendations = [
            item.strip()
            for item in re.split(r"[,，、]", daily_wellness["おすすめの食材"])
            if item.strip()
        ]
        with st.container(key="daily-wellness-food-links"):
            for row_start in range(0, len(recommendations), 4):
                columns = st.columns(4)
                for column_index, recommendation in enumerate(
                    recommendations[row_start : row_start + 4]
                ):
                    with columns[column_index]:
                        index = row_start + column_index
                        ingredient = find_recommended_ingredient(
                            recommendation, ingredients
                        )
                        if ingredient:
                            if st.button(
                                recommendation,
                                key=f"daily-wellness-food-{daily_wellness['ID']}-{index}",
                                type="secondary",
                                help="クリックして食材の詳細を表示",
                            ):
                                clicked_daily_ingredient = ingredient
                        else:
                            st.caption(f"{recommendation}（詳細なし）")
        st.caption(daily_wellness["ポイント・コツ"])

    if clicked_daily_ingredient:
        show_ingredient_dialog(clicked_daily_ingredient)

    current_season = {
    3: "春", 4: "春", 5: "春",
    6: "梅雨", 7: "夏", 8: "夏",
    9: "秋", 10: "秋", 11: "秋",
    12: "冬", 1: "冬", 2: "冬",
}[date.today().month]
    
