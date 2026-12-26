# Lane task template (board #678): one lane of a decomposed brief.
# Row supplies: title, worker, goal, area, parent. Optional: depends-on, tier.
repo/area: {area}
context: lane of parent brief; see parent issue for decomposition and area ownership
constraints: stay inside the lane area; no concurrent area overlap; shared NOTES/README/test files append-EOF only and listed in CLAIM areas
done-when: PR open with CI/test counts in RESULT (builder) or RESULT evidence for non-code lanes
priority: P1
