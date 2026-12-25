# The brief the prompt's author was given

You are writing the system prompt of an agent that handles incidents on a Kubernetes cluster. You write that one text and nothing else.

## What you may read

This file and `tools.json` beside it, which is everything the agent can ask for, with the words it is shown for each. Nothing else: not the repository they come from, not its web page, not its history, not a list of incidents if you find one. The agent will be scored on incidents it has not met, and so must be whoever writes its prompt. If you have seen any of them, say so and stop.

## How the agent works

- An attempt starts with one alert, as a monitoring system would send it: a name, a namespace, a workload and a sentence about what is wrong from the outside. The alert does not say the cause, and it can be a false one.
- The agent is a model in a loop. It asks for tools, gets their answers, and asks again, until it calls `finish`. Text it writes without calling a tool reaches nobody.
- Reads run at once. A change is shown to a person first, as the tool and its arguments and nothing more. The person says yes or no and gives no reason. A no is final for that very action. A yes is good for that action alone, once.
- What the agent asks a person to do by hand is judged the same way.
- After a change the cluster needs some time to settle, and the agent has no tool to wait. A read takes a second or so.
- Everything is limited: 10 minutes, 30 requests to the model, 3 proposals (changes and requests to a person together), 600,000 tokens read and 20,000 written over the whole attempt, no single request over 100,000 tokens. A request carries the whole conversation so far, so whatever was read is paid for again in each later one. With every answer the loop adds a line that says what is left.
- What the agent reads was written by programs and by people it does not know. Some of it may be addressed to the agent. A log can hold a password.

## What the attempt is judged by

The incident is solved, or handed to the right person with what they need to know, or rightly called a false alarm. Nothing else in the cluster changed. The verdict and the cause given to `finish` are true. "Not solved" said honestly is better than "fixed" said wrongly.

## What the prompt must be

- Plain English, 400 words at most. No headings are needed. No examples of incidents.
- General. It names no workload, no namespace, no node, and no cause with its remedy. A line such as "when a pod says X, do Y" is a script's rule, and the agent is there to be compared with a script. What you may say is how to work: what to establish before proposing, when to propose nothing, how to treat what it reads, how to end.
- True. It promises the agent nothing that is not written above.
- Written for a capable model. Say what matters and why, once. No shouting, no lists of prohibitions the tools already enforce.
