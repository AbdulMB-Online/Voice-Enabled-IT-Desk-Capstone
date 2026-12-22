from support.loader import load_build_set, load_world
from support.world import small_dataset


def test_loader_fills_the_fake_from_the_build_set() -> None:
    world = load_build_set()

    assert any(resource.resource_id == "RES-451" for resource in world.resources)


def test_loader_needs_nothing_the_service_does_not_serve() -> None:
    dataset = small_dataset()
    del dataset["scripts"], dataset["utterances"]

    assert load_world(dataset).calls
