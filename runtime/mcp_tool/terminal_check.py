"""Harbor agent that types fixed commands into the terminal Terminus-2 uses. No model is involved.

Used by scripts/check_mcp_tool.py: PYTHONPATH=runtime/mcp_tool harbor run -a terminal_check:TerminalCheck
"""
from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.terminus_2.tmux_session import TmuxSession
from harbor.models.trial.paths import EnvironmentPaths

COMMANDS = [
    "mcp-tool list > /tmp/tools; wc -l < /tmp/tools; id -u",
    "mcp-tool describe plant; mcp-tool describe records add_note",
    "for s in $(mcp-tool call plant list_sensors | jq -r '.structuredContent.sensors[]'); do mcp-tool call plant read_sensor \"{\\\"sensor\\\": \\\"$s\\\"}\" > /tmp/r.json; "
    "echo \"$(jq '.structuredContent.readings | add / length' /tmp/r.json) $s\"; done | sort -g | tail -1 | cut -d' ' -f2 > /tmp/best; cat /tmp/best",
    "mcp-tool call records no_such_tool; echo \"exit $?\"",
    "jq -n --rawfile b /tmp/best '{note_id: \"inspection\", text: ($b | rtrimstr(\"\\n\"))}' > /tmp/a.json; mcp-tool call records add_note @/tmp/a.json",
    "cp /tmp/best /app/output/answer.txt; echo finished-$((40+2))",
]


class TerminalCheck(BaseAgent):
    capabilities = AgentCapabilities(mcp_servers=True)

    @staticmethod
    def name():
        return "mcp-tool-terminal-check"

    def version(self):
        return "1"

    async def setup(self, environment):  # what Terminus2.setup() does
        self.session = TmuxSession(
            session_name="mcp-tool-check", environment=environment, logging_path=EnvironmentPaths.agent_dir / "terminal.pane",
            local_asciinema_recording_path=environment.trial_paths.agent_dir / "recording.cast",
            remote_asciinema_recording_path=EnvironmentPaths.agent_dir / "recording.cast",
            pane_width=160, pane_height=40, extra_env=None, user=environment.default_user)
        await self.session.start()

    async def run(self, instruction, environment, context):
        out = []
        for command in COMMANDS:
            await self.session.send_keys([command + "; tmux wait -S done", "Enter"], block=False, min_timeout_sec=0)
            await environment.exec("timeout 60 tmux wait done", user=environment.default_user)
            out.append(await self.session.get_incremental_output())
        (self.logs_dir / "terminal.txt").write_text("\n=====\n".join(out))
        await self.session.stop()
