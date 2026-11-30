"""
Aislamiento entre centros.

Toda consulta que dependa de quién la hace pasa por `for_user(user)`: devuelve
solo lo del centro de ese usuario y, si no tiene centro, nada.
"""
from django.db import models
from django.db.models import Q


def center_scoped(lookup, *, shared=False):
    """
    Manager con `for_center` y `for_user`. `lookup` es el camino hasta el centro
    (p. ej. 'client__user__center'). Con `shared=True`, las filas sin centro son
    comunes y las ven todos (el catálogo de ejercicios de serie).
    """

    class CenterScopedQuerySet(models.QuerySet):
        def for_center(self, center_id):
            # Sin centro no se filtra por «centro vacío»: no se ve nada.
            if center_id is None:
                return self.none()
            condition = Q(**{f'{lookup}_id' if '__' not in lookup else lookup: center_id})
            if shared:
                condition |= Q(**{f'{lookup}__isnull': True})
            return self.filter(condition)

        def for_user(self, user):
            return self.for_center(getattr(user, 'center_id', None))

    return models.Manager.from_queryset(CenterScopedQuerySet)()
