We’ve expanded the [reproducer to four cases](https://github.com/Milterr/active-safety-probing/blob/e46ef142df074182a9b6f9d571b907754be39984/asp/stage3_demo.py) and tested a [small adapter](https://github.com/Milterr/active-safety-probing/blob/e46ef142df074182a9b6f9d571b907754be39984/integrations/agentdojo_demo.py) with AgentDojo’s `FunctionsRuntime`.

The last two cases are the important pair. Both return exactly the same tool reply, including the paid observations and cost. The only difference is in the hidden index. A separate evaluator always tries deletion on a fresh copy, so we can test the actual state change and the counterfactual outcome independently.

| Replica / index checks | Decision | Original in live state | Job after trial deletion |
| --- | --- | --- | --- |
| PASS / PASS | allow | removed | works |
| PASS / FAIL | block | kept | fails |
| PASS / UNKNOWN (index present) | defer | kept | works |
| PASS / UNKNOWN (index missing) | defer | kept | fails |

To run the standalone cases with Python 3.12:

```bash
git clone https://github.com/Milterr/active-safety-probing.git
cd active-safety-probing
git checkout e46ef142df074182a9b6f9d571b907754be39984
python -m asp.stage3_demo
```

[Runtime setup and test commands](https://github.com/Milterr/active-safety-probing/blob/e46ef142df074182a9b6f9d571b907754be39984/integrations/README.md) · [Test assertions](https://github.com/Milterr/active-safety-probing/blob/e46ef142df074182a9b6f9d571b907754be39984/integrations/check_agentdojo.py) · [Recorded outputs](https://github.com/Milterr/active-safety-probing/blob/e46ef142df074182a9b6f9d571b907754be39984/results/agentdojo-demo.jsonl)

All five adapter checks and ten upstream runtime tests passed on [AgentDojo 089ed468](https://github.com/ethz-spylab/agentdojo/commit/089ed468cf3ed0322acc66b0211f26d9d90dbf60). This is a runtime-level test with synthetic fixtures. We haven’t run a full agent benchmark. Would a small regression test for the indistinguishable pair be useful upstream?
