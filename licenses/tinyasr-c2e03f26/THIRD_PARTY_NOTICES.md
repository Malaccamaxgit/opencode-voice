# tinyasr native dependency inventory

- Revision: `c2e03f26442ab2e4b9e14c3919a85eede2f86d84`
- Target: `x86_64-pc-windows-msvc`
- Feature set: `c-api`
- Crate: `tinyasr 0.1.0`, Apache-2.0
- Linked third-party crates: none

The pinned `Cargo.toml` has an empty `[dependencies]` table. `cargo generate-lockfile` followed by `cargo tree --target x86_64-pc-windows-msvc --features c-api --prefix none --format '{p} {l}'` listed only the root `tinyasr` package. The bundled DLL therefore needs only the tinyasr Apache-2.0 text in this directory.

The project build adds the `cdylib` crate type. That is a build configuration change and does not add a dependency.
