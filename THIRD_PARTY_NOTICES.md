# Third-party notices

## career-ops

`src/jobfarming/search/job_systems.py` and `src/jobfarming/search/fetch.py` (the job fetcher) follow the design of career-ops: the posting-URL patterns and API endpoints for Greenhouse, Ashby, Lever, Recruitee, Teamtailor, Workable, SmartRecruiters and Workday, the rules for reading a closed posting (including that a Lever or SmartRecruiters 404 is not proof of closure, and how Workday says a posting was withdrawn), and how each API's answer is turned into text. The code is a Python rewrite, not a copy.

`src/jobfarming/search/filters.py` (`years_required`, reading the years of experience a job asks for) is a close Python translation of the English rules in career-ops' `jd-years.mjs`, and `tests/test_filters.py` uses the real phrasings from its `tests/jd-years.test.mjs`. Matching a blocked company ignoring case and punctuation follows its blacklist. `src/jobfarming/search/scan.py` follows its scanner's core loop: read each board through its job system's public API, filter titles, skip postings already seen, and keep the new ones in a pipeline. `src/jobfarming/career_ops.py` (the import of a career-ops search) reads career-ops' own files, and its tables of tracker column headers and status names come from career-ops' `tracker-aliases.json` and `templates/states.yml`.

Source: https://github.com/career-ops-hq/career-ops

MIT License

Copyright (c) 2026 Santiago Fernández de Valderrama

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
