# mcpowersimpy plugin example

A minimal external package that adds to mcpowersimpy, without touching the core:

- an EEMS strategy `HoldSoc` (entry-point group `mcpowersimpy.strategies`), written against the
  EEMS API (`docs/modules/eems_api.md`);
- a data root `example` (entry-point group `mcpowersimpy.data_roots`): scenario data paths of the
  form `@example/example_sfoc.csv`.

The SFOC file is a synthetic illustration (four points), not engine data.

```sh
pip install -e examples/plugin_example
```

A scenario then uses `supervisor: {type: HoldSoc, units: {battery: ..., bess_converter: ...},
objectives: {soc_ref: 0.6}, config: {gain_pu: 2.0}}`. Unit types are added the same way through
the group `mcpowersimpy.units` (a callable `register(registry)`).
