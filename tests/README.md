# Lead handling tests

33 made-up leads run through the real chat endpoint, plus booking, session, rate limit and
model setting tests. Every name is invented. `harness.py` swaps in a fake database, calendar and
mail server and blocks the network, so a run can't reach live data and costs nothing.

Set up once, from the repo root:

    uv venv --python 3.10 tests/venv && uv pip install --python tests/venv/bin/python -r tests/requirements.txt

Run:

    tests/venv/bin/python -m pytest tests          # everything
    tests/venv/bin/python tests/run_leads.py       # scorecard for the lead set
    tests/venv/bin/python tests/run_leads.py R01   # one lead, with the conversation shown
    cd frontend && CI=true npx react-scripts test --watchAll=false

Scores for the lead set on 2026-12-30:

| area          | before | after |
|---------------|--------|-------|
| qualification | 7/15   | 15/15 |
| routing       | 2/14   | 14/14 |
| reliability   | 1/4    | 4/4   |
| total         | 10/33  | 33/33 |

The leads were chosen to probe weak spots, so 10/33 is not the share of real visitors who had trouble.
The AI's own answers are replaced by a fixed reply here. `compare_models.py` covers those, and makes
paid calls only with `--run`.

To change the lead set, edit `make_leads.py` and run it.
