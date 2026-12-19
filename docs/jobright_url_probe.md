# jobright.ai job URL probe

Written by `job-feed inspect-url`. One plain GET with no login and no JavaScript, to decide how Customize-Resume fetches job descriptions (Milestone 3).

| Field | Value |
| --- | --- |
| url | `"https://jobright.ai/jobs/info/6b26689e14df4cb6e63c91a1"` |
| jobright_id | `"6b26689e14df4cb6e63c91a1"` |
| probed_at | `"2026-12-19T21:43:24+00:00"` |
| status | `200` |
| redirects | `[]` |
| final_url | `"https://jobright.ai/jobs/info/6b26689e14df4cb6e63c91a1"` |
| content_type | `"text/html; charset=utf-8"` |
| html_bytes | `261161` |
| jsonld_types | `["JobPosting"]` |
| has_next_data | `true` |
| next_data_page_props | `["baseSalary", "dataSource", "externalJobDetailEasySignupGroup", "hasCandidatePreferenceEntry", "industryTagGroup", "initialIsMobile", "isMobile", "isSsrMobile", "isTntDetail", "jobHashedId", "jobLocation", "keepVisitorLayoutForPendingOnboarding", "logined", "pageUrl", "ssrUtmSource"]` |
| next_data_has_description_fields | `true` |
| has_apply_or_employer_link | `true` |
| login_wall_markers | `true` |
| needs_javascript_markers | `true` |
| visible_text_chars | `197170` |

## What this means

The page serves the job description to a plain HTTP client (JSON-LD JobPosting or __NEXT_DATA__ description fields), so Customize-Resume can read it without a browser.
