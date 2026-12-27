//! Starts `openplain lsp` for Zed.

use zed_extension_api::{
    self as zed, serde_json, settings::LspSettings, Command, LanguageServerId, Result, Worktree,
};

struct OpenPlain;

impl zed::Extension for OpenPlain {
    fn new() -> Self {
        OpenPlain
    }

    fn language_server_command(
        &mut self,
        id: &LanguageServerId,
        worktree: &Worktree,
    ) -> Result<Command> {
        let binary = LspSettings::for_worktree(id.as_ref(), worktree)
            .ok()
            .and_then(|s| s.binary);
        let (path, arguments) = match binary {
            Some(b) => (b.path, b.arguments),
            None => (None, None),
        };
        let command = path.or_else(|| worktree.which("openplain")).ok_or(
            "`openplain` was not found. Install it with `pip install \
             git+https://github.com/MistaMin/Open-Plain`, or set lsp.openplain.binary.path",
        )?;
        Ok(Command {
            command,
            args: arguments.unwrap_or_else(|| vec!["lsp".into()]),
            env: worktree.shell_env(),
        })
    }

    fn language_server_initialization_options(
        &mut self,
        id: &LanguageServerId,
        worktree: &Worktree,
    ) -> Result<Option<serde_json::Value>> {
        Ok(LspSettings::for_worktree(id.as_ref(), worktree)
            .ok()
            .and_then(|s| s.initialization_options))
    }
}

zed::register_extension!(OpenPlain);
