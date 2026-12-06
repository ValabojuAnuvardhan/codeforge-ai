from dataclasses import replace

import pytest

from pipeline.factory import FactoryError, validate_recipe_diversity
from pipeline.recipes import get_recipes


def test_factory_catalog_contains_five_substantive_behavior_axes():
    recipes = validate_recipe_diversity(get_recipes())

    assert len(recipes) == 5
    assert len({recipe.behavior_axis for recipe in recipes}) == 5
    assert len({recipe.category for recipe in recipes}) == 2
    assert {recipe.category for recipe in recipes} <= {
        "feature",
        "requirement_change",
    }


def test_diversity_gate_rejects_bug_fix_recipe():
    recipe = get_recipes()[0]

    with pytest.raises(FactoryError, match="out-of-scope"):
        validate_recipe_diversity((replace(recipe, category="bugfix"),))


def test_diversity_gate_rejects_reworded_duplicate_recipe():
    recipe = get_recipes()[0]
    duplicate = replace(
        recipe,
        slug="renamed-copy",
        feature_test_path="tests/test_codeforge_renamed_copy.py",
    )

    with pytest.raises(FactoryError, match="behavior axes"):
        validate_recipe_diversity((recipe, duplicate))


def test_diversity_gate_rejects_invalid_feature_test_python():
    recipe = get_recipes()[0]

    with pytest.raises(FactoryError, match="invalid Python"):
        validate_recipe_diversity((replace(recipe, feature_test="def test_broken(:"),))
