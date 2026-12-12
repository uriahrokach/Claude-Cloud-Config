from config_api.domain.policy import (
    PolicyLayer,
    ScopeType,
    find_forbidden_keys,
    find_lock_conflicts,
    merge_layers,
    order_layers,
)


def org(settings, locks=()):
    return PolicyLayer(ScopeType.ORG, "default", settings, frozenset(locks), version=1)


def group(name, settings, priority=0, locks=()):
    return PolicyLayer(ScopeType.GROUP, name, settings, frozenset(locks), priority, version=1)


def test_objects_merge_key_by_key_and_scalars_are_replaced():
    result = merge_layers(
        [
            org({"env": {"A": "1", "B": "1"}, "model": "x"}),
            group("t", {"env": {"B": "2"}, "model": "y"}),
        ]
    )
    assert result.settings == {"env": {"A": "1", "B": "2"}, "model": "y"}


def test_lists_are_combined_without_duplicates():
    result = merge_layers(
        [
            org({"permissions": {"deny": ["Read(./.env)"]}}),
            group("t", {"permissions": {"deny": ["Read(./.env)", "Bash(curl:*)"]}}),
        ]
    )
    assert result.settings["permissions"]["deny"] == ["Read(./.env)", "Bash(curl:*)"]


def test_locked_path_cannot_be_changed_by_later_layer():
    result = merge_layers(
        [org({"env": {"X": "org"}}, locks={"env.X"}), group("t", {"env": {"X": "team", "Y": "1"}})]
    )
    assert result.settings == {"env": {"X": "org", "Y": "1"}}
    assert [(i.path, i.locked_by) for i in result.ignored] == [("env.X", "org:default@v1")]


def test_lock_on_parent_covers_children():
    result = merge_layers(
        [
            org({"sandbox": {"enabled": True}}, locks={"sandbox"}),
            group("t", {"sandbox": {"enabled": False}}),
        ]
    )
    assert result.settings == {"sandbox": {"enabled": True}}


def test_replacing_object_holding_locked_child_is_ignored():
    result = merge_layers([org({"env": {"X": "1"}}, locks={"env.X"}), group("t", {"env": "oops"})])
    assert result.settings == {"env": {"X": "1"}}


def test_merge_does_not_mutate_inputs():
    base = {"permissions": {"deny": ["a"]}}
    merge_layers([org(base), group("t", {"permissions": {"deny": ["b"]}})])
    assert base == {"permissions": {"deny": ["a"]}}


def test_groups_ordered_after_org_by_priority_then_name():
    layers = order_layers([group("b", {}, 1), group("a", {}, 1), group("z", {}, 0), org({})])
    assert [layer.scope_name for layer in layers] == ["default", "z", "a", "b"]


def test_find_lock_conflicts_and_forbidden_keys():
    assert find_lock_conflicts({"env": {"X": "1", "Y": "2"}}, {"env.X"}) == ["env.X"]
    assert find_forbidden_keys({"policyHelper": {}, "model": "x"}) == ["policyHelper"]
