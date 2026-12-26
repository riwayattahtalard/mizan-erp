# backend/apps/odoo_import/client.py
"""
Thin XML-RPC client for an external Odoo server (tested against Odoo 11.0).

Odoo exposes two endpoints:
- ``/xmlrpc/2/common`` : version & authentication
- ``/xmlrpc/2/object`` : ``execute_kw(db, uid, password, model, method, args, kwargs)``
"""
import ssl
# Parseur neutralisé plus bas par defusedxml.xmlrpc.monkey_patch().
import xmlrpc.client  # nosec B411

import defusedxml.xmlrpc

# Réponses XML-RPC d'un serveur tiers : parseur durci contre les bombes XML
# (entités récursives, XXE) avant tout appel.
defusedxml.xmlrpc.monkey_patch()


class OdooClient:
    def __init__(self, url, db, username, password, verify_ssl=False, timeout=60):
        self.url = url.rstrip('/')
        self.db = db
        self.username = username
        self.password = password
        self.uid = None

        # Hosted instances often have certificates the runtime can't verify;
        # allow opting out of verification (data is read-only over an authenticated session).
        self._context = None
        if not verify_ssl:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            self._context = ctx

        import socket
        socket.setdefaulttimeout(timeout)

        self._common = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/common", context=self._context)
        self._models = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/object", context=self._context)

    def version(self):
        return self._common.version()

    def authenticate(self):
        self.uid = self._common.authenticate(self.db, self.username, self.password, {})
        if not self.uid:
            raise PermissionError("Authentification Odoo échouée : vérifiez la base, le login et le mot de passe.")
        return self.uid

    def execute(self, model, method, *args, **kwargs):
        if self.uid is None:
            self.authenticate()
        return self._models.execute_kw(self.db, self.uid, self.password, model, method, list(args), kwargs)

    def search_read(self, model, domain=None, fields=None, limit=None, offset=0, order=None,
                    include_archived=True):
        kwargs = {'fields': fields or []}
        if limit is not None:
            kwargs['limit'] = limit
        if offset:
            kwargs['offset'] = offset
        if order:
            kwargs['order'] = order
        if include_archived:
            # Migration must not drop archived records; Odoo hides them by default.
            kwargs['context'] = {'active_test': False}
        return self.execute(model, 'search_read', domain or [], **kwargs)

    def count(self, model, domain=None, include_archived=True):
        kwargs = {'context': {'active_test': False}} if include_archived else {}
        return self.execute(model, 'search_count', domain or [], **kwargs)
