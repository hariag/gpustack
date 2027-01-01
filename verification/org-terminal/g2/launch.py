import json
from pathlib import Path
import runpy
import sys

import tokenflash.server.server as module

real_factory = module.create_app
policy = Path('/state/enrolled-route-ids')
if policy.is_file():
    from tokenflash.api.workspace_route_identity import NativeWorkspaceReviewPolicy

    def factory(cfg):
        app = real_factory(cfg)
        app.state.native_workspace_review_policy = NativeWorkspaceReviewPolicy(
            enabled=True,
            route_ids=frozenset(json.loads(policy.read_text())),
        )

        @app.middleware('http')
        async def read_native_evidence(request, next_handler):
            response = await next_handler(request)
            captured = getattr(request.state, 'native_workspace_route_identity', None)
            if captured is not None:
                d = captured.decision
                with Path('/state/canonical-evidence.jsonl').open('a') as f:
                    f.write(
                        json.dumps(
                            dict(
                                operation_id=captured.operation_id.hex,
                                actor=d.actor_id,
                                consumer=d.consumer_principal_id,
                                route=d.route.id,
                                owner=d.route.owner_principal_id,
                                status=response.status_code,
                            )
                        )
                        + '\n'
                    )
            return response

        return app

    module.create_app = factory

sys.argv[0] = '/state/install/bin/tokenflash'
runpy.run_path(sys.argv[0], run_name='__main__')
