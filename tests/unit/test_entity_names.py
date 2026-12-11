"""When two names are the same pet or person. Names here are made up."""

from types import SimpleNamespace

import pytest

from agent_system.adapters.outbound.graph.entity_names import (
    clean_aliases,
    match_existing,
    merged_aliases,
    name_key,
    people_not_pets,
)

pytestmark = pytest.mark.unit

PETS = [
    {"id": "p1", "name": "Mo Mo", "aliases": ["Momo's", "Big Mo"], "mention_count": 20},
    {"id": "p2", "name": "Juniper", "aliases": ["Juni", "her"], "mention_count": 40},
]


def test_a_name_is_the_same_whatever_its_case_spacing_or_possessive():
    assert name_key("Mo Mo") == name_key("momo") == name_key("Mo-Mo’s") == name_key(" MOMO's ") == "momo"
    assert name_key(None) == ""


def test_aliases_keep_other_names_and_drop_pronouns_descriptions_and_respellings():
    given = ["Juni", "her", "dog", "one of the two dogs", "cool demeanor", "My Young Cat", "juniper", "Juniper’s", "Juni", "June Bug"]
    assert clean_aliases("Juniper", given) == ["Juni", "June Bug"]
    assert clean_aliases("Juniper", None) == []


@pytest.mark.parametrize(("name", "aliases", "expected"), [
    ("MoMo", [], "p1"),                    # another spelling
    ("mo mo's", [], "p1"),                 # possessive
    ("Big Mo", [], "p1"),                  # a stored nickname
    ("Moose", ["Mo Mo"], "p1"),            # a new nickname that names the pet as its alias
    ("Juni", [], "p2"),
    ("Jupiter", [], None),                 # close, but a different name
    ("her", [], None),                     # a pronoun stored as an alias years ago matches nothing
    ("", [], None),
])
def test_which_existing_pet_a_name_belongs_to(name, aliases, expected):
    found = match_existing(name, aliases, PETS)
    assert (found or {}).get("id") == expected


def test_the_name_itself_wins_over_an_alias_and_ties_go_to_the_most_mentioned():
    pets = [{"id": "a", "name": "Queenie", "aliases": ["Pip"], "mention_count": 50},
            {"id": "b", "name": "Pip", "aliases": [], "mention_count": 1}]
    assert match_existing("Pip", [], pets)["id"] == "b"
    twins = [{"id": "a", "name": "Queenie", "aliases": ["Pip"], "mention_count": 2},
             {"id": "b", "name": "Duchess", "aliases": ["Pip"], "mention_count": 9}]
    assert match_existing("Pip", [], twins)["id"] == "b"


def test_a_recognised_nickname_is_added_to_the_kept_pets_aliases():
    assert merged_aliases("Mo Mo", ["Big Mo", "her"], "Moose", ["Mo Mo", "the cat"]) == ["Big Mo", "Moose"]
    assert merged_aliases("Mo Mo", ["Big Mo"], "MoMo", []) == ["Big Mo"]     # a respelling adds nothing


def test_a_name_returned_as_both_a_person_and_a_pet_is_kept_only_as_the_pet():
    persons = [SimpleNamespace(name="Juniper", aliases=["dog"]), SimpleNamespace(name="Juni", aliases=[]),
               SimpleNamespace(name="Marisol", aliases=[])]
    pets = [SimpleNamespace(name="Juniper", aliases=["Juni"])]
    assert [p.name for p in people_not_pets(persons, pets)] == ["Marisol"]
    assert [p.name for p in people_not_pets(persons, [])] == ["Juniper", "Juni", "Marisol"]
