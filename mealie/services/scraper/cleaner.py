import contextlib
import functools
import html
import json
import numbers
import re
import typing
from datetime import datetime, timedelta
from urllib.parse import urlparse

import isodate
from slugify import slugify

from mealie.core.root_logger import get_logger
from mealie.lang.providers import Translator, get_all_translations
from mealie.schema.recipe.recipe import MAX_DURATION_SECONDS, RecipeDraft
from mealie.services.parser_services.parser_utils import extract_quantity_from_string

logger = get_logger("recipe-scraper")

NO_IMAGE = "no image"
"""Placeholder stored on a recipe that has no image. Not a URL, and must never be fetched."""


MATCH_CLOUDINARY_TRANSFORM = re.compile(r"^[a-z]{1,3}_[^,]+(,[a-z]{1,3}_[^,]+)*$")
""" Matches a Cloudinary transformation path segment `f_auto,q_auto,w_1200,h_640` (parameter names are 1-3 letters) """


MATCH_NUMBER = re.compile(r"\d+(?:\.\d+)?")
""" A bare number, e.g. `30` or `1.5` """

MATCH_DIGITS = re.compile(r"\d+([.,]\d+)?")
""" Allow for commas as decimals (common in Europe) """

MATCH_GRAMS = re.compile(r"\d\s*(?:g|gm|gr|grams?)\b", re.IGNORECASE)
""" A quantity in grams, e.g. `0.5 g`, `10g` or `2 grams`, but not `500 mg` """

MATCH_HTML_TAGS = re.compile(r"<[^<]+?>")
""" Matches HTML tags `<p>Text</p>` -> `Text` """

MATCH_LINE_BREAK_TAGS = re.compile(r"</p\s*>|<br\s*/?>", re.IGNORECASE)
""" Matches tags that end a line `</p>`, `<br>`, `<br/>` """

MATCH_SPACES_AROUND_NEWLINE = re.compile(r" *\n *")
""" Matches spaces next to a new line `Text \n Text` -> `Text\nText` """

MATCH_MULTI_SPACE = re.compile(r" +")
""" Matches multiple spaces `Hello    World` -> `Hello World` """

MATCH_ERRONEOUS_WHITE_SPACE = re.compile(r"\n\s*\n")
""" Matches multiple new lines and removes erroneous white space """


def clean(recipe_data: RecipeDraft | dict, translator: Translator, url=None) -> RecipeDraft:
    """Main entrypoint to clean a recipe extracted from the web
    and format the data into an accectable format for the database

    Args:
        recipe_data (dict): raw recipe or recipe dictionary

    Returns:
        dict: cleaned recipe dictionary
    """
    if not isinstance(recipe_data, dict):
        # format the recipe like a scraped dictionary. Ingredients are flattened to their display
        # text, but keep their section titles and the reference ids instruction steps link to,
        # which are otherwise lost on the way through
        recipe_data_dict = recipe_data.model_dump(by_alias=True)
        recipe_data_dict["recipeIngredient"] = [
            {"note": ing.display, "referenceId": ing.reference_id} | ({"title": ing.title} if ing.title else {})
            for ing in recipe_data.recipe_ingredient
        ]

        recipe_data = recipe_data_dict

    recipe_data["slug"] = slugify(recipe_data.get("name", ""))
    recipe_data["description"] = clean_string(recipe_data.get("description", ""))

    for time_key in ("prepTime", "performTime", "totalTime"):
        seconds_key = f"{time_key}Seconds"
        seconds = clean_duration(recipe_data.get(time_key)) if recipe_data.get(seconds_key) is None else None
        if seconds is not None:
            recipe_data[seconds_key] = seconds
            recipe_data[time_key] = None
        else:
            recipe_data[time_key] = clean_time(recipe_data.get(time_key), translator)

    recipe_data["recipeServings"], recipe_data["recipeYieldQuantity"], recipe_data["recipeYield"] = clean_yield(
        recipe_data.get("recipeYield")
    )
    recipe_data["recipeCategory"] = clean_categories(recipe_data.get("recipeCategory", []))
    recipe_data["recipeIngredient"] = clean_ingredients(recipe_data.get("recipeIngredient", []))
    recipe_data["recipeInstructions"] = clean_instructions(recipe_data.get("recipeInstructions", []))

    recipe_data["image"] = clean_image(recipe_data.get("image"))[0]
    recipe_data["orgURL"] = url or recipe_data.get("orgURL")
    recipe_data["notes"] = clean_notes(recipe_data.get("notes"))
    recipe_data["rating"] = clean_int(recipe_data.get("rating"))

    return RecipeDraft(**recipe_data)


def clean_string(text: str | list | int | float) -> str:
    """Cleans a string of HTML tags and extra white space"""
    if not isinstance(text, str):
        if isinstance(text, list):
            if text:
                return clean_string(text[0])
            else:
                text = ""
        elif text is None:
            text = ""
        else:
            text = str(text)

    if not text:
        return ""

    text = typing.cast(str, text)  # at this point we know text is a string

    cleaned_text = html.unescape(text)
    cleaned_text = MATCH_LINE_BREAK_TAGS.sub("\n", cleaned_text)
    cleaned_text = MATCH_HTML_TAGS.sub("", cleaned_text)
    cleaned_text = cleaned_text.replace("\xa0", " ").replace("\t", " ")
    cleaned_text = MATCH_MULTI_SPACE.sub(" ", cleaned_text)
    cleaned_text = MATCH_SPACES_AROUND_NEWLINE.sub("\n", cleaned_text)
    cleaned_text = MATCH_ERRONEOUS_WHITE_SPACE.sub("\n\n", cleaned_text)

    return cleaned_text.strip()


def clean_image(image: str | list | dict | None = None, default: str = NO_IMAGE) -> list[str]:
    """
    image attempts to parse the image field from a recipe and return a string. Currenty

    Supported Structures:
        - `https://example.com` - A string
        - `{ "url": "https://example.com" }` - A dictionary with a `url` key
        - `["https://example.com"]` - A list of strings
        - `[{ "url": "https://example.com" }]` - A list of dictionaries with a `url` key

    Raises:
        TypeError: If the image field is not a supported type a TypeError is raised.

    Returns:
        list[str]: list of urls, or [default] if input is empty
    """
    if not image:
        return [default]

    match image:
        case str(image):
            urls = [image]
        case [str(_), *_]:
            # Only return non-null strings in list
            urls = [x for x in image if x]
        case [{"url": str(_)}, *_]:
            urls = [x["url"] for x in image if "url" in x]
        case {"url": str(image)}:
            urls = [image]
        case [{"@id": str(_)}, *_]:
            urls = [x["@id"] for x in image if "@id" in x]
        case _:
            logger.exception(f"Unexpected type for image: {type(image)}, {image}")
            return [default]

    return [clean_image_url(url) for url in urls]


def clean_image_url(url: str) -> str:
    """
    Removes resizing from an image url that would distort the image.

    Cloudinary scales an image to exactly the requested size when both a width and a height
    are given without a crop mode, so e.g. a 3:2 photo requested as `w_1200,h_640` comes back
    stretched. Dropping the height keeps the requested width and the original aspect ratio.

    Cloudinary is served from `res.cloudinary.com` and from many sites' own domains, so this
    goes by the URL's path rather than its host.
    """
    parsed = urlparse(url)
    segments = parsed.path.split("/")
    # the last segment is the file name, never a transformation
    for i, segment in enumerate(segments[:-1]):
        if not MATCH_CLOUDINARY_TRANSFORM.match(segment):
            continue

        params = segment.split(",")
        keys = {param.split("_", 1)[0] for param in params}
        if {"w", "h"} <= keys and "c" not in keys:
            segments[i] = ",".join(param for param in params if not param.startswith("h_"))

    return parsed._replace(path="/".join(segments)).geturl()


def is_how_to_section(entry: typing.Any) -> bool:
    """schema.org groups steps with `@type: HowToSection`; some sites spell the key `type`."""
    return isinstance(entry, dict) and "HowToSection" in (entry.get("@type"), entry.get("type"))


def _step_heading(instruction: dict) -> str:
    """Return the step's own heading, which Mealie stores as `summary`.

    schema.org calls it `HowToStep.name`, but sites routinely fill that with a copy of the
    text, or with the text truncated, so a name the text already opens with is dropped
    rather than shown twice. This is the rule recipe_scrapers applies to the same field.
    """
    if summary := instruction.get("summary"):
        return clean_string(summary)

    name = instruction.get("name")
    if not isinstance(name, str) or not name.strip():
        return ""

    # compare the cleaned forms: a name carrying HTML entities would otherwise sail past
    # the check against text that has already had them decoded
    heading = clean_string(name).strip()
    if not heading:
        return ""

    # sites also truncate the text into the name (yummly's "Step 1: Preheat oven to 425…"),
    # and a heading cut off mid word is worse than no heading at all
    if heading.endswith(("...", "\u2026")):
        return ""

    text = clean_string(instruction.get("text") or "")
    if text.casefold().startswith(heading.rstrip(". \u2026").casefold()):
        return ""

    return heading


def _step_image(image: typing.Any) -> str | None:
    """Pick one usable image per step, including schema.org ImageObject values."""
    for candidate in image if isinstance(image, list) else [image]:
        if isinstance(candidate, dict):
            candidate = candidate.get("url") or candidate.get("contentUrl") or candidate.get("@id")
        if isinstance(candidate, str) and candidate.strip():
            try:
                return clean_image_url(candidate.strip())
            except ValueError:
                continue
    return None


def clean_instructions(steps_object: list | dict | str, default: list | None = None) -> list[dict]:
    """
    instructions attempts to parse the instructions field from a recipe and return a list of
    dictionaries. See match statement for supported types and structures

    Raises:
        TypeError: If the instructions field is not a supported type a TypeError is raised.

    Returns:
        list[dict]: An ordered list of dictionaries with the key `text`, plus `title` on the
        first step of a named HowToSection, which is where Mealie stores a section heading.
        Steps from a recipe being cleaned again also keep their links and duration
    """
    if not steps_object:
        return default or []

    match steps_object:
        case [*_] if any(is_how_to_section(step) for step in steps_object):
            # HowToSections should have the following layout,
            # {
            #  "@type": "HowToSection",
            #  "name": "Section A",
            #  "itemListElement": [
            #    {
            #      "@type": "HowToStep",
            #      "text": "Instruction A"
            #    },
            # }
            #
            # Some sites (e.g. NYT Cooking) emit empty HowToSection placeholders
            # with no itemListElement key, or use "item" per the schema.org spec.
            # Use .get() with both fallbacks so those sections are skipped gracefully.
            steps_object = typing.cast(list, steps_object)

            instructions: list[dict] = []
            for entry in steps_object:
                if not is_how_to_section(entry):
                    # a recipe can open with a few loose steps and only then start
                    # grouping them, so both kinds share the one list
                    instructions.extend(clean_instructions([entry]))
                    continue

                section_steps = clean_instructions(entry.get("itemListElement", entry.get("item", [])))
                if not section_steps:
                    continue

                # a section heading lives on the first step of the section (RecipeStep.title),
                # which is how the frontend groups the steps that follow it
                if section_title := clean_string(entry.get("name") or entry.get("Name") or ""):
                    section_steps = [section_steps[0] | {"title": section_title}, *section_steps[1:]]

                instructions.extend(section_steps)

            return instructions
        case [{"text": str()}, *_]:
            # The is the most common case. Most other operations eventually resolve to this
            # match case before being converted to a list of instructions
            #
            # [
            #   {"text": "Instruction A"},
            #   {"text": "Instruction B"},
            # ]
            #
            return [
                {"text": _sanitize_instruction_text(instruction["text"])}
                | ({"title": instruction["title"]} if instruction.get("title") else {})
                | ({"image": image} if (image := _step_image(instruction.get("image"))) else {})
                | ({"summary": heading} if (heading := _step_heading(instruction)) else {})
                | ({"ingredientReferences": refs} if (refs := instruction.get("ingredientReferences")) else {})
                | ({"noteReferences": refs} if (refs := instruction.get("noteReferences")) else {})
                | ({"durationSeconds": seconds} if (seconds := instruction.get("durationSeconds")) else {})
                for instruction in steps_object
                if "text" in instruction and instruction["text"].strip()
            ]
        case {"text": str()}:
            # A single step is sometimes passed as a bare dict rather than a list of one
            #
            # {"@type": "HowToStep", "text": "Instruction A"}
            #
            return clean_instructions([steps_object])
        case {"@type": "HowToSection"} | {"type": "HowToSection"}:
            # Likewise, a recipe with only one section may pass that section on its own
            return clean_instructions([steps_object])
        case {0: {"text": str()}} | {"0": {"text": str()}} | {1: {"text": str()}} | {"1": {"text": str()}}:
            # Some recipes have a dict with a string key representing the index, unsure if these can
            # be an int or not so we match against both. Additionally, we match against both 0 and 1 indexed
            # list like dicts.
            #
            # {
            #     "0": {"text": "Instruction A"},
            #     "1": {"text": "Instruction B"},
            # }
            #
            steps_object = typing.cast(dict, steps_object)
            return clean_instructions(list(steps_object.values()))
        case str(step_as_str):
            # Strings are weird, some sites return a single string with newlines
            # others returns a json string for some reasons
            #
            # "Instruction A\nInstruction B\nInstruction C"
            # '{"0": {"text": "Instruction A"}, "1": {"text": "Instruction B"}, "2": {"text": "Instruction C"}}'
            #
            if step_as_str.startswith("[") or step_as_str.startswith("{"):
                try:
                    return clean_instructions(json.loads(step_as_str))
                except json.JSONDecodeError:
                    pass
            return [
                {"text": _sanitize_instruction_text(instruction)}
                for instruction in step_as_str.splitlines()
                if instruction.strip()
            ]
        case [str(), *_]:
            # Assume list of strings is a valid list of instructions
            #
            # [
            #   "Instruction A",
            #   "Instruction B",
            # ]
            #
            return [
                {"text": _sanitize_instruction_text(instruction)} for instruction in steps_object if instruction.strip()
            ]
        case _:
            raise TypeError(f"Unexpected type for instructions: {type(steps_object)}, {steps_object}")


def _sanitize_instruction_text(line: str | dict) -> str:
    """
    _sanitize_instructions_text does some basic checking if the value is a string or dictionary
    and returns the value of the `text` key if it is a dictionary. The returned string is passed through the
    `clean_string` function to remove any html tags and extra whitespace in a loop until the string
    is stable.

    Calling `clean_string` in a loop is necessary because some sites return a string with erroneously escaped
    html tags or markup.
    """
    if isinstance(line, dict):
        # Some Recipes dotnot adhear to schema
        try:
            line = line["text"]
        except Exception:
            line = ""

    if not line:
        return ""

    line = typing.cast(str, line)
    clean_line = clean_string(line.strip())

    while not clean_line == (clean_line := clean_string(clean_line)):
        pass

    return clean_line


def unwrap_text_node(value: typing.Any) -> typing.Any:
    """
    schema.org permits any Text subtype wherever a plain string is expected, so an
    ingredient may arrive as `{"@type": "PronounceableText", "textValue": "1 cup flour"}`
    rather than `"1 cup flour"`. Instacart emits these. Returns the inner string when the
    value is such a wrapper, otherwise returns it untouched.
    """
    if isinstance(value, dict) and "textValue" in value:
        text = value.get("textValue")
        if isinstance(text, str):
            return text
    return value


def clean_ingredients(ingredients: list | str | None, default: list | None = None) -> list[str | dict]:
    """
    ingredient attempts to parse the ingredients field from a recipe and return a list of

    Supported Structures:
        - `["1 cup flour"]` - A list of strings
        - `[{"@type": "PronounceableText", "textValue": "1 cup flour"}]` - schema.org Text nodes
        - `"1 cup flour"` - A string
        - `None` - returns an empty list

    Raises:
        TypeError: If the ingredients field is not a supported type a TypeError is raised.
    """
    match ingredients:
        case None:
            return default or []
        case list(ingredients):
            cleaned_ingredients: list[str | dict] = []
            for ing in ingredients:
                ing = unwrap_text_node(ing)
                if isinstance(ing, dict):
                    cleaned_ingredients.append({clean_string(k): clean_string(v) for k, v in ing.items()})
                else:
                    cleaned_ingredients.append(clean_string(ing))
            return cleaned_ingredients
        case [str()]:
            return [clean_string(ingredient) for ingredient in ingredients]
        case str(ingredients):
            return [clean_string(ingredient) for ingredient in ingredients.splitlines() if ingredient.strip()]
        case _:
            raise TypeError(f"Unexpected type for ingredients: {type(ingredients)}, {ingredients}")


def clean_int(val: str | int | None, min: int | None = None, max: int | None = None):
    if val is None or isinstance(val, int):
        return val

    filtered_val = "".join(c for c in val if c.isnumeric())
    if not filtered_val:
        return None

    val = int(filtered_val)
    if min is None or max is None:
        return val

    if not (min <= val <= max):
        return None

    return val


def clean_notes(notes: typing.Any) -> list[dict] | None:
    if not isinstance(notes, list):
        return None

    parsed_notes: list[dict] = []
    for note in notes:
        if not isinstance(note, str | dict):
            continue

        if isinstance(note, dict):
            if "text" not in note:
                continue

            if "title" not in note:
                note["title"] = ""

            parsed_notes.append(note)
            continue

        parsed_notes.append({"title": "", "text": note})

    return parsed_notes


@functools.lru_cache
def _get_servings_options() -> set[str]:
    options: set[str] = set()
    for key in [
        "recipe.servings-text.makes",
        "recipe.servings-text.serves",
        "recipe.servings-text.serving",
        "recipe.servings-text.servings",
        "recipe.servings-text.yield",
        "recipe.servings-text.yields",
    ]:
        options.update([t.strip().lower() for t in get_all_translations(key).values()])

    return options


def _is_serving_string(txt: str) -> bool:
    txt = txt.strip().lower()
    for option in _get_servings_options():
        if option in txt.strip().lower():
            return True
    return False


def clean_yield(yields: str | list[str] | None) -> tuple[float, float, str]:
    """
    yield_amount attemps to parse out the yield amount from a recipe.

    Supported Structures:
        - `"4 servings"` - returns the string unmodified
        - `["4 servings", "4 Pies"]` - returns the last value

    Returns:
        float: The servings, if it can be parsed else 0
        float: The yield quantity, if it can be parsed else 0
        str: The yield amount, if it can be parsed else an empty string
    """
    servings_qty: float = 0
    yld_qty: float = 0
    yld_str = ""

    if not yields:
        return servings_qty, yld_qty, yld_str

    if not isinstance(yields, list):
        yields = [yields]

    for yld in yields:
        if not yld:
            continue
        if not isinstance(yld, str):
            yld = str(yld)

        qty, txt = extract_quantity_from_string(yld)
        if qty and _is_serving_string(yld):
            servings_qty = qty
        else:
            yld_qty = qty
            yld_str = txt

    return servings_qty, yld_qty, yld_str


def clean_duration(time_entry: typing.Any) -> int | None:
    """
    The duration in seconds, when `time_entry` is structured. Anything else returns None,
    and should be kept as text with `clean_time`.

    Supported Structures:
        - `"PT1H30M"` - returns 5400
        - `30` or `"30"` - assumed to be in minutes, returns 1800
        - `timedelta(hours=1)` - returns 3600
        - `{"minValue": "PT1H"}` or `["PT1H", ...]` - the first value, returns 3600

    Durations that aren't positive, or don't fit in the database, return None.
    """
    match time_entry:
        case bool():
            return None
        case numbers.Number():
            seconds = float(time_entry) * 60  # type: ignore
        case str():
            value = time_entry.strip()
            if MATCH_NUMBER.fullmatch(value):
                seconds = float(value) * 60
            elif (delta := parse_duration(value)) is not None:
                seconds = delta.total_seconds()
            else:
                return None
        case timedelta():
            seconds = time_entry.total_seconds()
        case {"minValue": value}:
            return clean_duration(value)
        case [first, *_]:
            return clean_duration(first)
        case _:
            return None

    if not 0 < seconds <= MAX_DURATION_SECONDS:
        return None
    return round(seconds) or None


def clean_time(time_entry: str | timedelta | int | float | None, translator: Translator) -> None | str:
    """_summary_

    Supported Structures:
        - `None` - returns None
        - `"PT1H"` - returns "1 hour"
        - `"PT1H30M"` - returns "1 hour 30 minutes"
        - `"P1D"` - returns "1 day"
        - `timedelta(hours=1, minutes=30)` - returns "1 hour 30 minutes"
        - `{"minValue": "PT1H30M"}` - returns "1 hour 30 minutes"
        - `30` - as a `int` or `float` assumed to be in minutes, returns "30 minutes"

    Raises:
        TypeError: if the type is not supported a TypeError is raised

    Returns:
        None | str: None if the time_entry is None, otherwise a string representing the time
    """
    if not time_entry:
        return None

    match time_entry:
        case numbers.Number():
            # type checked by case statement
            return clean_time(timedelta(minutes=time_entry), translator)  # type: ignore
        case str(time_entry):
            if not time_entry.strip():
                return None

            # Anything that isn't a duration, or is a negative one, is kept as text
            delta = parse_duration(time_entry)
            if delta is None or delta < timedelta(0):
                return str(time_entry)
            return clean_time(timedelta(seconds=int(delta.total_seconds())), translator)
        case timedelta():
            # A zero or negative duration isn't a time worth showing
            return pretty_print_timedelta(time_entry, translator) if time_entry > timedelta(0) else None
        case {"minValue": str(value)}:
            return clean_time(value, translator)
        case [str(), *_]:
            return clean_time(time_entry[0], translator)
        case datetime():
            # TODO: Not sure what to do here
            return str(time_entry)
        case _:
            logger.warning(
                "[SCRAPER] Unexpected type(%s) or structure for variable time_entry: %s", type(time_entry), time_entry
            )
            return None


def parse_duration(value: str) -> timedelta | None:
    """
    Parses an ISO 8601 duration string, e.g. `"PT1H30M"`, into a timedelta.

    Returns None if it isn't one, or if it has years or months, which have no fixed length.
    """
    try:
        delta = isodate.parse_duration(value.strip().upper())
    except isodate.ISO8601Error, ValueError:
        return None

    return delta if isinstance(delta, timedelta) else None


def pretty_print_timedelta(t: timedelta, translator: Translator, max_components=None, max_decimal_places=2):
    """
    Print a pretty string for a timedelta.
    For example datetime.timedelta(days=2, seconds=17280) will be printed as '2 days 4 Hours 48 Minutes'.
    Setting max_components to e.g. 1 will change this to '2.2 days', where the number of decimal
    points can also be set.
    """
    time_scale_translation_keys_dict = {
        timedelta(days=365): "datetime.year",
        timedelta(days=1): "datetime.day",
        timedelta(hours=1): "datetime.hour",
        timedelta(minutes=1): "datetime.minute",
        timedelta(seconds=1): "datetime.second",
        timedelta(microseconds=1000): "datetime.millisecond",
        timedelta(microseconds=1): "datetime.microsecond",
    }
    count = 0
    out_list = []
    for scale, scale_translation_key in time_scale_translation_keys_dict.items():
        if t >= scale:
            count += 1
            n = t / scale if count == max_components else int(t / scale)
            t -= n * scale

            n_txt = str(round(n, max_decimal_places))
            if n_txt[-2:] == ".0":
                n_txt = n_txt[:-2]

            scale_value = translator.t(scale_translation_key, count=n)
            out_list.append(f"{n_txt} {scale_value}")

    if out_list == []:
        return "none"
    return " ".join(out_list)


def clean_categories(category: str | list) -> list[str]:
    if not category:
        return []

    match category:
        case str(category):
            if not category.strip():
                return []
            # Split comma-separated categories
            return [cat.strip().title() for cat in category.split(",") if cat.strip()]
        case [str(), *_]:
            return [cat.strip().title() for cat in category if cat.strip()]
        case [{"name": str(), "slug": str()}, *_]:
            # Special case for when we use the cleaner to cleanup a migration.
            #
            # [
            #     { "name": "Dessert", "slug": "dessert"}
            # ]
            #
            return [cat["name"] for cat in category if "name" in cat]
        case int() | float():
            # Handling for numeric values returned as categories
            return []
        case _:
            raise TypeError(f"Unexpected type for category: {type(category)}, {category}")


def clean_tools(data: typing.Any) -> list[str]:
    if not isinstance(data, list):
        data = [data]

    tools = []
    for tool in data:
        if isinstance(tool, dict):
            tool = tool.get("name")
        if isinstance(tool, str) and tool.strip():
            tools.append(clean_string(tool))

    return tools


def clean_tags(data: str | list[str]) -> list[str]:
    """
    Gets keywords as a list or natural language list and returns
    them into a list of strings of individual tags
    """
    if not data:
        return []

    match data:
        case [str(), *_]:
            return [tag.strip().title() for tag in data if tag.strip()]
        case str(data):
            return clean_tags(data.split(","))
        case _:
            return []
            # should probably raise exception
            # raise TypeError(f"Unexpected type for tags: {type(data)}, {data}")


def clean_nutrition(nutrition: dict | None) -> dict[str, str]:
    """
    clean_nutrition takes a dictionary of nutrition information and cleans it up
    to be stored in the database. It will remove any keys that are not in the
    list of valid keys

    Assumptionas:
        - All units are supplied in grams, expect sodium and cholesterol which maybe be in milligrams

    Returns:
        dict[str, str]: If the argument is None, or not a dictionary, an empty dictionary is returned
    """
    if not isinstance(nutrition, dict):
        return {}

    output_nutrition = {}
    for key, val in nutrition.items():
        with contextlib.suppress(AttributeError, TypeError):
            if matched_digits := MATCH_DIGITS.search(val):
                output_nutrition[key] = matched_digits.group(0).replace(",", ".")

    for key in ["sodiumContent", "cholesterolContent"]:
        if key not in output_nutrition:
            continue
        if val := nutrition.get(key, None):
            if isinstance(val, str) and MATCH_GRAMS.search(val):
                with contextlib.suppress(AttributeError, TypeError):
                    output_nutrition[key] = str(float(output_nutrition[key]) * 1000)

    for key in ["calories"]:
        if val := nutrition.get(key, None):
            if isinstance(val, int | float):
                with contextlib.suppress(AttributeError, TypeError):
                    output_nutrition[key] = str(val)

    return output_nutrition
