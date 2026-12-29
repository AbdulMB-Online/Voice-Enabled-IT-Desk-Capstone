"""What a model made of an opening, judged against the call script (VOI-29)."""

from typing import Any

import pytest

from harness.opening_scores import Miss, score

GLEN = ["larkspurglen", "larkspurglenworkspace", "res1"]
LANE = ["juniperlane", "juniperlaneworkspace", "res2"]
ACCESS = {"need": "access", "resource_id": "RES-1"}
PROBLEM = {"need": "problem", "service_id": "SVC-2"}
STATUS = {"need": "status", "ticket_ref": "IT-2310"}


def script(
    opening: str, *needs: dict[str, str], interrupt: bool = False, **accept: list[str]
) -> dict[str, Any]:
    return {
        "opening": [{"text": opening, "confidence": 0.9}],
        "slots": {name: {"accept": forms} for name, forms in accept.items()},
        "interrupt": [{"text": "wait", "confidence": 0.9}] if interrupt else [],
        "truth": {"needs": list(needs)},
    }


def read(*needs: dict[str, object], **call: object) -> dict[str, Any]:
    """The facts as the app writes them: each detail with its value."""

    def held(details: dict[str, object]) -> dict[str, Any]:
        return {name: {"value": value} for name, value in details.items()}

    return {"facts": {"needs": [{"statement": "s", **held(need)} for need in needs], **held(call)}}


def misses(said: dict[str, Any], made: dict[str, Any] | None) -> list[tuple[str, str]]:
    return [(miss.detail, miss.kind) for miss in score({"C1": said}, {"C1": made}).misses]


def test_score_fewer_needs_than_the_caller_has_names_the_call() -> None:
    held = score({"C1": script("two things", STATUS, STATUS)}, {"C1": read({})})

    assert held.misses == (Miss("C1", "needs", "missed"),)


def test_score_more_needs_than_the_caller_has_is_wrong() -> None:
    assert misses(script("hello", STATUS), read({}, {})) == [("needs", "wrong")]


def test_score_need_raised_by_interrupting_is_not_expected_yet() -> None:
    assert misses(script("hello", STATUS, STATUS, interrupt=True), read({})) == []


def test_score_counts_what_was_right_and_what_was_expected() -> None:
    two = script("two things", STATUS, STATUS)

    held = score({"C1": two, "C2": two}, {"C1": read({}, {}), "C2": read({})})

    assert held.totals == {"needs": (1, 2)}


def test_score_detail_that_was_said_and_not_recorded_is_missed() -> None:
    said = script("access to larkspur glen", ACCESS, resource=GLEN)

    assert misses(said, read({})) == [("resource", "missed")]


@pytest.mark.parametrize(("accept", "value"), [(["1500", "threepm"], "16:00"), ([], "15:00")])
def test_score_value_not_accepted_by_the_script_is_wrong(accept: list[str], value: str) -> None:
    said = script("by three pm", ACCESS, deadline=accept)

    assert misses(said, read({"deadline": value})) == [("deadline", "wrong")]


def test_score_value_written_another_way_than_in_the_script_is_right() -> None:
    said = script("by three pm", ACCESS, deadline=["1500", "threepm"])

    assert misses(said, read({"deadline": "15:00"})) == []


def test_score_detail_that_was_not_said_is_not_expected() -> None:
    said = script("the glen please larkspur", ACCESS, deadline=["1500", "threepm"])

    assert misses(said, read({})) == []


def test_score_form_that_only_appears_inside_other_words_was_not_said() -> None:
    said = script("the panel glint is broken", STATUS, resource=["nelgli"])

    assert misses(said, read({})) == []


def test_score_detail_whose_script_accepts_anything_is_not_judged() -> None:
    said = script("it used to work", STATUS, worked_before=["*"])

    assert misses(said, read({"worked_before": True})) == []


def test_score_ticket_number_is_found_as_it_is_spoken() -> None:
    said = script("ticket two three one oh", STATUS, ticket_ref=["2310", "it2310"])

    assert misses(said, read({})) == [("ticket_ref", "missed")]


def test_score_repeated_digit_is_part_of_the_number() -> None:
    said = script("ticket double two one oh", STATUS, ticket_ref=["2210", "it2210"])

    assert misses(said, read({})) == [("ticket_ref", "missed")]


def test_score_two_names_need_two_values() -> None:
    names = [*GLEN, *LANE]
    said = script("larkspur glen and also juniper lane", ACCESS, ACCESS, resource=names)

    assert misses(said, read({"resource": "RES-1"}, {})) == [("resource", "missed")]


def test_score_one_name_in_two_forms_is_one_value() -> None:
    said = script("the larkspur glen workspace", ACCESS, resource=GLEN)

    assert misses(said, read({"resource": "RES-1"})) == []


def test_score_workspace_named_is_not_expected_as_a_service_too() -> None:
    said = script("access to larkspur glen", ACCESS, resource=GLEN, service=[*GLEN, "svc1"])

    assert misses(said, read({"resource": "RES-1"})) == []


def test_score_number_that_is_not_people_is_no_head_count() -> None:
    said = script("two things please", STATUS, scope=["2", "two"])

    assert misses(said, read({})) == []


@pytest.mark.parametrize("opening", ["it is down for four others", "its just me", "twelve of us"])
def test_score_head_count_that_was_said_is_expected(opening: str) -> None:
    said = script(opening, STATUS, scope=["5", "five", "1", "justme"])

    assert misses(said, read({})) == [("scope", "missed")]


def test_score_problem_without_a_symptom_is_missed() -> None:
    said = script("mail is down", PROBLEM, symptom=["*"])

    assert misses(said, read({})) == [("symptom", "missed")]


def test_score_symptom_in_any_words_is_right() -> None:
    held = score(
        {"C1": script("mail is down", PROBLEM, symptom=["*"])},
        {"C1": read({"symptom": "is down"})},
    )

    assert held.totals == {"needs": (1, 1), "symptom": (1, 1)}


def test_score_employee_number_is_read_from_the_call() -> None:
    said = script("im e one two", STATUS, employee_id=["12", "e12"])

    assert misses(said, read({}, employee_number="E12")) == []


@pytest.mark.parametrize("accept", [["bld1", "potterhouse"], ["site1", "potterhouse"]])
def test_score_place_is_right_by_its_building_or_site(accept: list[str]) -> None:
    said = script("im in potter house", STATUS, location=accept)
    made = read({}, location={"site_id": "SITE-1", "building_id": "BLD-1"})

    assert misses(said, made) == []


PEOPLE = {"E12": "EMP-1", "E13": "EMP-2"}


@pytest.mark.parametrize(("number", "expected"), [("E12", []), ("E13", [("principal", "wrong")])])
def test_score_person_is_right_by_their_number_when_the_script_has_only_their_id(
    number: str, expected: list[tuple[str, str]]
) -> None:
    said = script("ada park asked me to call", STATUS, principal=["adapark", "emp1"])

    held = score({"C1": said}, {"C1": read({"principal": number})}, PEOPLE)

    assert [(miss.detail, miss.kind) for miss in held.misses] == expected


def test_score_person_the_company_does_not_have_is_wrong() -> None:
    said = script("ada park asked me to call", STATUS, principal=["adapark", "emp1"])

    assert misses(said, read({"principal": "E99"})) == [("principal", "wrong")]


def test_score_misheard_name_is_left_to_a_person() -> None:
    said = script("access to lark spare glen", ACCESS, resource=GLEN)

    assert misses(said, read({})) == [("resource", "check")]


def test_score_ticket_number_misheard_is_left_to_a_person() -> None:
    said = script("ticket two three one", STATUS, ticket_ref=["2310", "it2310"])

    assert misses(said, read({})) == [("ticket_ref", "check")]


def test_score_what_a_person_must_check_is_not_counted() -> None:
    said = script("access to lark spare glen", ACCESS, resource=GLEN)

    assert score({"C1": said}, {"C1": read({})}).totals == {"needs": (1, 1)}


def test_score_share_right_is_over_every_detail() -> None:
    said = script("read only on larkspur glen", ACCESS, resource=GLEN, access_level=["readonly"])

    assert score({"C1": said}, {"C1": read({"resource": "RES-1"})}).share_right == 2 / 3


def test_score_share_right_with_nothing_expected_is_whole() -> None:
    assert score({}, {}).share_right == 1.0


def test_score_misses_are_listed_in_order() -> None:
    said = script("hello", STATUS, STATUS)

    held = score({"C2": said, "C1": said}, {"C2": None, "C1": None})

    assert [miss.call_id for miss in held.misses] == ["C1", "C2"]


def test_score_opening_the_app_could_not_read_misses_all_of_it() -> None:
    said = script("access to larkspur glen", ACCESS, resource=GLEN)

    assert misses(said, None) == [("needs", "missed"), ("resource", "missed")]


def test_score_detail_the_app_wrote_as_empty_was_not_recorded() -> None:
    said = script("mail is down", PROBLEM, symptom=["*"])
    made = {"facts": {"needs": [{"statement": "s", "symptom": None}]}}

    assert misses(said, made) == [("symptom", "missed")]


def test_score_two_problems_need_two_symptoms() -> None:
    said = script("two things", PROBLEM, PROBLEM, symptom=["*"])

    assert misses(said, read({"symptom": "is down"}, {})) == [("symptom", "missed")]


def test_score_misheard_name_that_was_recorded_needs_no_check() -> None:
    said = script("access to lark spare glen", ACCESS, resource=GLEN)

    assert misses(said, read({"resource": "RES-1"})) == []


def test_score_name_with_a_number_word_in_it_is_found() -> None:
    said = script("access to pier nine", ACCESS, resource=["piernine", "res9"])

    assert misses(said, read({})) == [("resource", "missed")]


def test_score_name_heard_with_an_apostrophe_is_found() -> None:
    said = script("access to miller's gate", ACCESS, resource=["millersgate", "res9"])

    assert misses(said, read({})) == [("resource", "missed")]
