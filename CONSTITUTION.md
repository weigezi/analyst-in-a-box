# AIB Product Constitution v1 (finalized 2026-12-18)

[中文](CONSTITUTION.zh.md)

## I. Goal (North Star)

AIB turns "what an analyst is" into a design: follow the steps an analyst takes in everyday work, use only a few tables, and carry out one proper analysis; then, at very low cost (pick a few questions, keep correcting, no model fine-tuning), train the AI into an analyst that can carry one analysis through to the end.

What we want is **the process done right**, not a conclusion that happens to come out right on one question. Specific cases serve only as evidence; they are not the source of the design, and they are not placed in the most prominent position.

## II. Five red lines (touch one, and the change is sent straight back)

1. **No fitting thresholds.** Do not adjust a default threshold, add a special-case branch, or rewrite a check to get around it, for one particular question or one particular answer.
2. **Explain the principle first.** Every new rule must be explainable apart from any specific question, in general analytical reasoning or an accounting identity. If it cannot be explained that way, no code may be written. A rule must not contain a field name, a value, or a number chosen for one particular question.
3. **Counterexamples required.** Every new rule comes with two kinds of neutral tests: cases that should trigger it, and controls that should not. Showing only that "this question came out right" does not count as passing.
4. **Close out like an analyst.** Getting the numbers right does not mean the answer handed in is right. The report is consistent from start to finish; the same point is made only once; the main cause, secondary causes and offsetting items already found must not be dropped when gathered into the final conclusion, nor fall back to the level above. The writing reads like a professional analyst's, without the AI feel.
5. **No going backwards.** Fixing one problem must not make already-correct general scenarios, already-passing checks or other questions worse. A change must not incidentally break something else (for example, the main chart).

## III. Effort and stopping

- Before starting each piece of work, state how much effort it is expected to take and what counts as done.
- If the same small change shows no change in verification results for two rounds in a row, stop and look for the direction again; do not keep spending quota.
- If the direction has not been found, or the process is stuck and cannot move forward, stop promptly and say so clearly; do not pretend to work.

## IV. Three checkpoints

1. **Before starting (task card).** Every task card has three lines: why this rule is general; how the counterexamples will be tested; how much effort this round takes. If these cannot be written, the work is not assigned.
2. **Before merging (review).** Independent review checks the five red lines one by one and sends the change back if it touches any one of them. Only after the review says "pass" on the code itself may a merge be requested; merging into main is approved by the project owner.
3. **At retrospectives (regular retrospectives and reviews).** Keep the record against this constitution: which items were met, and which were departed from.

## V. Amending the constitution

Only the project owner may change this constitution. No development, review or coordination agent may loosen a clause in passing while making a change. Each change records the date and the original wording.
