# Warehouse: the bundled sample

[`warehouse.json`](warehouse.json) is the description `plumbbridge demo` uses (a copy of
`plumbbridge/warehouse.json`, kept identical by a test). It has one read operation, `lookup_stock`,
and one write operation, `reserve_stock`, with a shared `$ref` parameter and an enum.

See what an agent would get:

```sh
python -m plumbbridge tools examples/warehouse/warehouse.json
```

Only `lookup_stock` is exposed: write operations are opt-in. Opt in to the write as well:

```sh
python -m plumbbridge tools examples/warehouse/warehouse.json --tool lookup_stock --tool reserve_stock
```

See it run end to end, with the real MCP server and a simulated warehouse API on 127.0.0.1:

```sh
python -m plumbbridge demo
```
