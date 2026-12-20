Install the SDFormat coding support into the Global opencode config.

Do all of the following:

1. Create `.opencode/skills/sdformat/SKILL.md` with a skill that:
   - has YAML frontmatter with `name: SDFormat 1.4 coding` and `description: Use when authoring, reviewing, validating, or debugging SDFormat .sdf files, especially against SDFormat 1.4.`;
   - is described as useful for authoring, reviewing, validating, and debugging SDFormat `.sdf` files, especially SDFormat 1.4;
   - treats the `sdformat` and `sdformat-tutorials` OpenCode references as the source of truth;
   - points to https://sdformat.org/spec/1.4/ as the public specification index;
   - requires the agent to identify the target SDFormat version before editing;
   - requires reading the matching `sdf/<version>/*.sdf` description files before relying on required elements, attributes, defaults, or child cardinality;
   - warns against mixing 1.5+ pose-frame semantics into 1.4 files;
   - distinguishes the SDFormat spec version from the `libsdformat` release version;
   - covers authoring, reviewing/debugging, and validation workflows;
   - asks for structural review when no local validator is available instead of claiming tool validation.
   - includes these concrete workflow rules:
     - determine the target SDFormat version first and default to 1.4 only when requested or implied by `<sdf version="1.4">`;
     - read the matching `sdf/<version>/*.sdf` description files before relying on required elements, attributes, defaults, or child cardinality;
     - do not apply 1.5+ pose-frame semantics to 1.4 files;
     - distinguish SDFormat spec version from `libsdformat` release version;
     - preserve unrelated XML, comments, names, plugins, and elements.

2. Merge the following reference configuration into the project OpenCode config. Prefer `.opencode/opencode.jsonc` when project-local config is allowed; otherwise use the existing project `opencode.jsonc`. Preserve every unrelated setting, provider, model, MCP server, plugin, instruction, and skill. Do not overwrite the file wholesale unless it does not exist.

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "references": {
    "sdformat": {
      "repository": "gazebosim/sdformat",
      "branch": "main",
      "description": "Use for SDFormat specification details, element definitions, attributes, and version 1.4 schema files"
    },
    "sdformat-tutorials": {
      "repository": "gazebosim/sdf_tutorials",
      "branch": "master",
      "description": "Use for SDFormat tutorials, concepts, examples, and proposals"
    }
  }
}
```

3. Verify:
   - `.opencode/skills/sdformat/SKILL.md` exists and has YAML frontmatter with `name` and `description`;
   - the config parses as JSONC;
   - both reference aliases (`sdformat` and `sdformat-tutorials`) are present;
   - unrelated config values were not removed.

4. Report exactly which files were created or modified. Do not add extra documentation files unless the user asks.
