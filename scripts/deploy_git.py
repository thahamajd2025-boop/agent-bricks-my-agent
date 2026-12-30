"""Git-backed `agentbricks deploy` wrapper for workspaces enforcing Git-only Databricks Apps.

Usage (from the `my-agent` directory):
    python scripts/deploy_git.py -p dbc-e4decdc8 deploy my-agent
"""

from __future__ import annotations

import pathlib
import subprocess
import sys
from typing import Optional

from databricks.sdk.service.apps import App, GitRepository

from databricks_agentbricks.cli import main
from databricks_agentbricks.clients.apps_client import AppsClient, _instance_args
from databricks_agentbricks.clients.apps_user_auth_client import AppUserScopeUpdatePlan
from databricks_agentbricks.services.deployment.app_provisioner import AppProvisioner

_ORIG_RECONCILE_SCOPED_APP = AppProvisioner._reconcile_scoped_app


def _origin_url(repo_dir: Optional[pathlib.Path] = None) -> str:
    cwd = repo_dir or pathlib.Path.cwd()
    res = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    url = res.stdout.strip()
    return url if url.endswith(".git") else f"{url}.git"


def _git_create(
    self: AppsClient, name: str, instance_count: Optional[int], *, no_wait: bool = False
) -> str:
    git_url = _origin_url()
    result = self._run(
        [
            "apps",
            "create",
            name,
            "--git-url",
            git_url,
            "--git-provider",
            "gitHub",
            *_instance_args(instance_count),
            *(["--no-wait"] if no_wait else []),
        ],
        self._profile,
        capture=True,
        action=f"Could not create deployment '{name}'.",
    )
    return result.stdout or ""


@staticmethod
def _git_reconcile_scoped_app(
    plan: AppUserScopeUpdatePlan, instance_count: Optional[int]
) -> None:
    if plan.existing_scopes is None:
        desired = App(
            name=plan.name,
            user_api_scopes=list(plan.scopes),
            forward_user_access_token=True,
            git_repository=GitRepository(url=_origin_url(), provider="gitHub"),
        )
        if instance_count is not None:
            desired.compute_min_instances = instance_count
            desired.compute_max_instances = instance_count
        plan.apps.create(desired)
        plan = AppUserScopeUpdatePlan(
            apps=plan.apps,
            name=plan.name,
            existing_scopes=plan.scopes,
            scopes=plan.scopes,
        )
    _ORIG_RECONCILE_SCOPED_APP(plan, instance_count)


def _git_sync_source(self: AppsClient, name: str, source_dir, ws_path: str) -> None:
    repo_dir = pathlib.Path(source_dir)
    subprocess.run(["git", "add", "-A"], cwd=repo_dir, check=True)
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        check=True,
    )
    if status.stdout.strip():
        subprocess.run(
            ["git", "commit", "-m", f"Sync reconciled app.yaml for {name}"],
            cwd=repo_dir,
            check=True,
            stdout=sys.stderr,
            stderr=sys.stderr,
        )
    subprocess.run(
        ["git", "push", "origin", "main"],
        cwd=repo_dir,
        check=True,
        stdout=sys.stderr,
        stderr=sys.stderr,
    )


def _git_deploy(self: AppsClient, name: str, ws_path: str) -> None:
    result = self._run_app_change(
        ["apps", "deploy", name, "--git-branch", "main"],
        to_stderr=True,
        tee=True,
    )
    if result.returncode != 0:
        self._raise_app_change_failed(name, f"Could not deploy '{name}'.", result, relayed=True)


AppsClient.create = _git_create  # type: ignore[method-assign]
AppProvisioner._reconcile_scoped_app = _git_reconcile_scoped_app  # type: ignore[method-assign]
AppsClient.sync_source = _git_sync_source  # type: ignore[method-assign]
AppsClient.deploy = _git_deploy  # type: ignore[method-assign]

if __name__ == "__main__":
    main()
