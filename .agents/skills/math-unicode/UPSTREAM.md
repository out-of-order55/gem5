# Upstream source

- Repository: https://github.com/vladimirrott/claude-math
- Version: 0.6.0
- Commit: `76418df34a6467ecab2f4eb60f5a9c83638ecced`
- Skill path: `skills/math-unicode/`
- License: MIT; see [LICENSE](LICENSE).

The skill body and references are unchanged. The description frontmatter is
encoded as a YAML block scalar because its upstream unquoted colon makes the
header invalid YAML. The Claude-specific `disable-model-invocation: false`
field is omitted for Codex frontmatter compatibility; its default automatic
invocation behavior is preserved. The repository
`AGENTS.md` requires loading this skill for every response containing math,
regardless of display surface, overriding the upstream activation scope.
