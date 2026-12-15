# Synthetic fixture

One recorded-status persistence run. The endpoint is the next usable dated
recorded tumor status. This research baseline has no clinical validation.

issued-run.json is the original store envelope. Its payload contains the
issued_state (selector, source, revision, observations and status evidence),
eligibility, request, policy, output and record creation time. Clinical days
are relative to recorded diagnosis. Only the synthetic fixture has an arrival
sequence. Real event order does not establish historical availability.

The other files were created for export. request.json, policy.json and
support.json represent the request, policy and contributing rows. output.json
represents the original result. Their filenames are export conventions.
The artifact digest identifies adapter source only.
Any evaluation-*.json files are separate saved comparisons, never inputs.
The root datePublished is export time. No execution boundaries or agent
were recorded. This package grants no rights to redistribute source data.
