# Jenkins review checklist

Questions to ask of the diff, by area. Not every item applies; skip what the change doesn't touch.
Report a finding only with a concrete scenario where it goes wrong.

## Security

- **Web methods.** Every new or changed `doXxx`, `@WebMethod`, `@JavaScriptMethod` and public
  getter reachable through Stapler is a URL. Does it check the right permission
  (`checkPermission`, `hasPermission`) on the right object (item, not Jenkins, when it acts on an
  item)? Does a state-changing method require POST (`@POST`, `@RequirePOST`)? Do `doCheckXxx` and
  `doFillXxxItems` methods that touch credentials, the network or files check permission?
- **New URL surface by accident.** A new public `getFoo()` returning an object makes `/foo/`
  routable. Is that object safe to expose to anyone with Read?
- **XSS.** Jelly files must have `<?jelly escape-by-default='true'?>`. Look for
  `<j:out value=...>`, `${h.rawHtml(...)}`, `innerHTML`, string-built HTML in Java or JS, and
  markup formatters bypassed. Test names, build descriptions, file contents and console text are
  user controlled.
- **CSP.** No inline `<script>` bodies, inline event handlers (`onclick=`), `javascript:` URLs or
  `eval`. Use adjuncts or `st:adjunct` with data attributes.
- **XML and parsing.** XXE: XML parsers must disable external entities and DTDs (use
  `XMLUtils`, or configure `XMLInputFactory`/`DocumentBuilderFactory`/`SAXParser` explicitly).
  Unbounded input sizes, zip slip in archives, YAML/JSON deserialization into arbitrary types.
- **Files.** Paths from users or build output: traversal (`..`), symlinks leaving the workspace
  or artifacts directory, `FilePath` on the controller where it should be on the agent.
- **Remoting.** Callables sent to agents (`MasterToSlaveCallable`) must not trust their result;
  code must not run agent-supplied data as controller-side logic. No `SlaveToMasterCallable`.
- **Secrets.** Credentials and tokens stored as `Secret`, never logged, never in a form field's
  plain value, never in `config.xml` or `build.xml` in clear text.
- **Scripts.** Groovy or other script evaluation must go through script-security (sandbox or
  approval).
- **SSRF.** URLs a user configures that the controller fetches need a permission check and
  POST on any test-connection button.
- **Dependencies.** New or upgraded libraries: known CVEs, shading, license.

## Performance

- Work on the request thread that grows with history: iterating `getBuilds()` loads every build
  from disk; prefer `RunList` limits, `getBuildByNumber`, or a cache.
- Parsing or computing on every page view what could be computed once at build time and stored.
- Large test results, logs or archives read fully into memory; prefer streaming.
- Remoting calls in a loop (one round trip per file or test); batch them in one callable.
- `Run.save()` or `Job.save()` in a loop, or under a lock.
- Locks held across I/O or remoting; `synchronized` on shared objects like `Jenkins` or a job.
- Caches without bounds or invalidation; static maps keyed by builds or jobs (memory leaks).
- Regex compilation, `String.format` or reflection in hot loops.
- Frontend: large DOMs rendered all at once, synchronous XHR, many requests per row, new heavy
  JS dependencies in the bundle.

## Correctness

- **Old data.** Fields added to persisted classes are `null` (or `0`/`false`) when an old build
  or config is loaded. Is there a `readResolve` or null-safe default? Renamed or removed fields
  need XStream aliases or `@Deprecated transient` fields so old data still loads.
- **API compatibility.** Changed or removed public/protected API used by other plugins: check
  with the `jenkins-usage-in-plugins` skill. Prefer deprecating over removing; `@Restricted` for
  new internals.
- **Pipeline.** `@DataBoundConstructor`/`@DataBoundSetter` and `@Symbol` changes break existing
  Pipelines and JCasC. Steps must survive restart (serializable state, no non-serializable fields
  held across `sh`). Behaviour inside `parallel` and with multiple invocations per build.
- **Concurrency.** Concurrent builds of the same job, actions mutated while being rendered,
  lazy-loaded fields read without synchronization.
- **Edge cases.** Empty, null, huge, non-ASCII and duplicate inputs; first build; deleted
  builds; renamed or moved jobs and folders; agents offline.
- **Tests.** Do they fail without the change? Do they assert the behaviour, not the
  implementation? Is there a guard test for the behaviour that must not change?
- **Docs and help.** Help files, README, `CHANGELOG`, `Messages.properties` updated with the
  behaviour.

## Simplicity

- Is there a smaller change that fixes the same problem?
- Does it reimplement something core, the plugin, or a library already provides?
- New configuration options: is the option needed, or is there one right behaviour?
- Dead code, unused parameters, speculative generality, copy-pasted blocks.
- Abstractions with one caller; indirection that makes the code harder to follow.
- Comments that explain what rather than why, or are out of date with the code.

## User experience

- Uses the Jenkins design library components and symbols (`l:icon`, `<l:card>`, `jenkins-*`
  CSS classes) rather than custom markup and styles.
- Works in the dark theme and at narrow widths; no hard-coded colours (use CSS variables).
- Text: clear, sentence case, consistent with the rest of Jenkins; in `Messages.properties`, not
  hard-coded, so it can be translated.
- Empty, loading and error states; what a user with only Read permission sees.
- Accessibility: labels on inputs and icon-only buttons, keyboard reachable, visible focus,
  meaningful link text, heading order.
- Behaviour change visible to existing users: is it expected, or a surprise? Is it in the
  changelog/PR description for the release notes?
- Links and URLs stay stable (bookmarks, REST API consumers).
