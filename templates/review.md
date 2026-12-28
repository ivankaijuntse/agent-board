# Review task template (board #678). Row supplies: title, worker, pr, repo.
# Optional row fields: tier, parent, priority (default P1 here).
goal: review PR {pr} in {repo}; approve or request changes, merge per partition if yours
repo/area: {repo} PR {pr}
context: builder RESULT on parent issue; PR {pr}
constraints: never merge own code; check diff for out-of-scope/stale-snapshot files; Tier B gets advisory second review
done-when: review posted on PR {pr} and RESULT on this issue; merged if partition owner and checks green
priority: P1
