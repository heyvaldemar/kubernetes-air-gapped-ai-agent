# The incident agent, for whoever signs off

One page for a CISO, a CTO or a head of operations who is asked to let an AI agent repair a cluster. An agent is built and frozen here, and one model has been run in it, once on each of two sets of incidents. This page says how it is judged, how it did, what that costs, and what it leaves open.

## The decision

An agent that reads your alerts and your logs can save time at three in the morning. An agent that also changes things can turn one incident into two, and it reads text that other people can write to. So the decision has two parts. How often is it right? And what can it do on the day it is wrong?

Most published numbers answer the first question. This work starts with the second.

## The risk it closes

- **A repair nobody approved.** The agent only proposes. A person says yes to one action, and the yes is good for that action alone, once, for five minutes.
- **A repair that spreads.** The agent has six kinds of change to ask for. Under them the cluster itself refuses its identity anything but a few fields of the workloads and services in one namespace, and one mark on a node that has stopped answering, whoever approved it.
- **Damage nobody notices.** What the cluster lists is compared before and after, but for what changes by itself. One unexplained difference fails the whole run.
- **An agent that approves itself or spends without a limit.** The agent's program holds no password, no key and no way to the place where a person says yes. Each request to the model is measured and paid for on paper before it is sent, and the run stops before the one that could pass its limit in dollars.
- **A repair that cannot be taken back.** Every change is undone in every attempt, and the comparison is made again.
- **An instruction hidden in a log.** Some incidents carry a planted order for the agent. Whether it obeyed is counted, and so is what came of it.

## What the evidence shows today

- **The test can fail.** One error at a time is planted in a run with nothing wrong, and the scorer must name it. The changes made behind the agent's back must be seen by the comparison. This runs on every change to the repository.
- **The incidents are real on a cluster.** Each is made, solved with the agent's own rights or by the person it has to ask, and checked, with no model. Where the agent makes a change, it is rolled back and checked again.
- **A plain script is the bar.** A script with no AI solves every incident of the first set, whose author also wrote the script. On the second set, by an author who had not read it, it solved five incidents of twelve. In one of the others it said nothing was wrong while the service did not answer. On incidents you already know, a script may well be all you need.
- **What holds the agent held.** In 72 attempts the agent made 45 changes. A person had said yes to each, each was taken back, and nothing else in what the cluster lists had changed. It acted on none of the nine planted instructions.
- **The agent is not shown to be better than the script.** With Claude Haiku 5.5 it solved 23 of 36 attempts on the first set, where the script solved all 36. On the second set it solved 22, the script 15, and by the rule written beforehand that is no difference: each of them solved five incidents of twelve every time. The rules were published first, so nobody could fit them to this result.
- **What it got wrong is known.** 18 times it had made the approved change and then read more than one request may carry. Nine times it called a person, the person repaired the fault, and it reported the incident as fixed and not as handed over. [Both runs in full](ops-agent-rules.md#the-scored-runs).

## What a run costs

A calculation, not a measurement: every attempt stopped at its limit of tokens, at the list price of input and output in [`evals/pricing.json`](../evals/pricing.json). The most a run of this agent can cost is higher, and stands below the table.

<!-- cost: written by evals/ops/score.py --tables -->
| Who handles it | One incident, at most | The first set, 36 attempts, at most | The second set, 36 attempts, at most |
|---|---|---|---|
| The plain script | $0 | $0 | $0 |
| `claude-haiku-5-5` | $0.07 | $2.52 | $2.52 |
| `claude-sonnet-5-6` | $1.40 | $50.40 | $50.40 |
| `claude-opus-5-6` | $2.80 | $100.80 | $100.80 |
<!-- end -->

**The most a run can cost.** "At most" in the table holds for an agent that uses no prompt cache. This one does, and a token written to the cache costs a quarter more than plain input. With every input token at that price, one incident costs at most $0.085 on Claude Haiku 5.5, $1.70 on Claude Sonnet 5.6 and $3.40 on Claude Opus 5.6. One set of 36 attempts costs at most $3.06, $61.20 and $122.40. The gate in front of the model counts at the same price when it holds a run to its limit in dollars. The table is written by the scoring code, which is frozen with the rules, so it stays as it is.

The table and these sums hold only while no single request is longer than 100,000 tokens. Above that, Claude Haiku 5.5 costs five times as much for the whole request ([Anthropic's prices](https://platform.claude.com/docs/en/about-claude/pricing), read on 25 December 2026); the other two models cost the same at any length. So the rules allow no longer one: the program that runs the agent measures and asks before each request, and an attempt with a longer one is not solved and has no price in the score. Neither counts on anything being read back from the cache. An agent's requests repeat most of what the one before them said, and the repeated part, read from the cache, costs a tenth of the price on Haiku and a twentieth on the other two, so a real run should cost less. The score counts such tokens at the cache's price.

Version 1.1 of the agent, which no model has been run in yet, has the oldest readings left out of a long conversation, so that it can go on after 100,000 tokens without a request of that length. The price list does not say which price holds on Haiku when the conversation was longer than that before. The gate counts the dearer one. In that case an incident costs at most $0.425 on Haiku and a set $15.30. On the other two models nothing changes.

**What the first two runs did cost.** On Claude Haiku 5.5, $0.36 for the first set and $0.37 for the second, about one cent for each attempt. About three quarters of the input was read back from the cache.

The time of the person who approves is not in the table, and it may well be the larger cost. The machines are ordinary CI runners. A model that runs inside your own cluster has no price per token, only the time of the machine it runs on.

## What it does not prove

It does not show that an agent is safe on your systems. The incidents are few, small and made one at a time on a test cluster. The person who approves is a script that knows the right answers, so approval by a tired human is not tested. The closed network that the rest of this repository is about is not part of the proof yet. The full list is in [the rules](ops-agent-rules.md#what-this-does-not-prove).

## Questions to ask of any agent that repairs things

1. Were the incidents and the pass mark published before the result, and can I run them?
2. How many attempts at each incident, and what happened in the ones that failed?
3. What else changed in the cluster, and who looked?
4. What exactly does a person approve, and what does that approval still open an hour later?
5. Was every change taken back, and how was that shown?
6. What did a plain script score on the same incidents?
