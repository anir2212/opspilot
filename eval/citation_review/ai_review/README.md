# AI pre-review of the blinded citation packet

On 29 October 2026, two independent GPT-6.1 Sol agents read the same 30-item blinded packet and `docs/CITATION_RUBRIC.md`. Each wrote labels to a separate file without seeing the other agent's labels, the sealed key, or the unblinded export. Their outputs are in `labels_sol_a.csv` and `labels_sol_b.csv`. `comparison.csv` places their labels and notes side by side for manual inspection. Item IDs and claim text match the original blank packet exactly.

Both AI reviewers chose 1 `supports_claim`, 27 `unsupported`, and 2 `ambiguous`, with 30/30 matching labels. Agreement between two instances of the same model can reflect shared mistakes, so these are **AI pre-review labels, not human validation or a human semantic citation precision estimate**. The original `packet/labels_A.csv` and `packet/labels_B.csv` remain blank for independent human review. The sealed key and unblinded exports were not used in this pre-review.

To check an item, open `comparison.csv` next to `../packet/packet.txt` and apply `../../../docs/CITATION_RUBRIC.md` to the claim and the exact source shown. The `note` columns explain each reviewer's reasoning. You can mark corrections in your own copy; keep the original human label files blank until human labellers independently complete them.
