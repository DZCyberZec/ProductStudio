# Example 2: strategic evaluation of a fictional product

An invented product, "PlantPal" (a plant-watering reminder app), evaluated as a paid subscription. There is no real product or market data behind it. The point is the shape of the work: alternatives, sourced claims, risks and a decision threshold.

## Files

| File | Purpose |
|---|---|
| `briefing.json` | Briefing spec with five criteria and a "medium" budget |
| `ILLUSTRATIVE-EVALUATION.md` | Hand-written sample of the shape of a final report |

## Reproduce the safe part (no model call)

```sh
ENGINE=/path/to/ProductStudio
python3 "$ENGINE/ops/productlab.py" new demo-plantpal --spec "$ENGINE/examples/02-strategic-evaluation-productlab/briefing.json"
python3 "$ENGINE/ops/productlab.py" show demo-plantpal
```

The budget in this briefing (25/10/35/50 web calls, 2,000,000 tokens) is the "medium" size described in the ProductLab skill. `model_calls` stays at 8.

## Run it

Same as example 1: `start demo-plantpal --confirm <confirm_code>` from an Orca terminal, only on a certified installation. For a consultation without a research run, see ProductDev `consult --mode strategy` in [docs/productdev.md](../../docs/productdev.md).
