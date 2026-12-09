"""
Aislamiento entre centros.

Toda consulta que dependa de quién la hace pasa por `for_user(user)`: devuelve
solo lo del centro de ese usuario y, si no tiene centro, nada.
"""
from django.db import models
from django.db.models import Q


def center_scoped(lookup, *, shared=False, own=None):
    """
    Manager con `for_center` y `for_user`. `lookup` es el camino hasta el centro
    (p. ej. 'client__user__center'). Con `shared=True`, las filas sin centro son
    comunes y las ven todos (el catálogo de ejercicios de serie). `own` es el
    camino hasta el entrenador del cliente: a quien no puede ver a todos los
    clientes, `for_user` le deja solo lo de los suyos.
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
            qs = self.for_center(getattr(user, 'center_id', None))
            if own and getattr(user, 'is_trainer', False) and not user.sees_all_clients:
                qs = qs.filter(**{own: user})
            return qs

    return models.Manager.from_queryset(CenterScopedQuerySet)()
