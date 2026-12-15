"""CLI entry: ``auth serve --data-dir … --base-url …``."""

import argparse
import json
import logging
from pathlib import Path

from . import __version__
from .api import build_server, build_server_for_port
from meeting_shared.ready import write_ready
from .config import FeishuAppCredentials, Config, load_credentials, load_config
from meeting_shared.jsonlog import setup_logging
from .service import AuthService

LOG = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description='会参谋 OAuth 鉴权服务（auth 节点）')
    parser.add_argument('--version', action='version', version=__version__)
    sub = parser.add_subparsers(dest='command', required=True)

    check = sub.add_parser('check', help='validate configuration and exit')
    check.add_argument('--data-dir', type=Path, default=Path('data'))

    serve = sub.add_parser('serve', help='run the auth service')
    serve.add_argument('--data-dir', type=Path, default=Path('data'))
    serve.add_argument('--port', type=int, default=8381)
    serve.add_argument('--base-url', default=None,
                       help='externally reachable base (required unless --stub; '
                            'stub derives it from the bound port)')
    serve.add_argument('--state-ttl', type=int, default=600)
    serve.add_argument('--admin-callback-url', default=None,
                       help='admin-site login callback (default <base-url>'
                            + '/admin/oauth/callback)')
    serve.add_argument('--host', default='127.0.0.1')
    serve.add_argument('--stub', action='store_true',
                       help='stub OAuth transport (integration bed only; code=open_id)')
    serve.add_argument('--ready-file', default=None,
                       help='write actual bind host/port JSON after startup')

    args = parser.parse_args()
    setup_logging('auth', version=__version__)

    if args.command == 'check':
        credentials = load_credentials(args.data_dir)
        print(json.dumps({'status': 'ok', 'app_id': credentials.app_id,
                          'data_dir': str(args.data_dir)}))
        return

    if args.base_url is None and not args.stub:
        parser.error('--base-url is required unless --stub is set')

    def build_service(actual_port):
        base_url = args.base_url or f'http://{args.host}:{actual_port}'
        try:
            config = load_config(args.data_dir, port=actual_port, base_url=base_url,
                                 state_ttl_s=args.state_ttl)
        except Exception:
            if not args.stub:
                raise
            config = Config(credentials=FeishuAppCredentials('stub-app', 'stub-secret'),
                            data_dir=args.data_dir, port=actual_port,
                            base_url=base_url, state_ttl_s=args.state_ttl)
        transport = None
        if args.stub:
            from .stub_transport import StubTransport
            transport = StubTransport()
        return AuthService(config.credentials, config.data_dir, base_url=config.base_url,
                           state_ttl_s=config.state_ttl_s, transport=transport,
                           admin_callback_url=args.admin_callback_url)

    if args.base_url is None:
        server = build_server_for_port(build_service, host=args.host, port=args.port)
        service = server.RequestHandlerClass.service
    else:
        service = build_service(args.port)
        server = build_server(service, host=args.host, port=args.port)
    write_ready(args.ready_file, 'auth', args.host, server.server_address[1])
    LOG.info('auth %s listening on %s (redirect %s)%s', __version__,
             server.server_address, service.redirect_uri,
             ' [STUB TRANSPORT]' if args.stub else '')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
