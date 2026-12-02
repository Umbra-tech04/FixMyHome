from asgiref.sync import sync_to_async
from django.contrib.auth.backends import ModelBackend

from accounts.models import Company, CompanyStatus, Role


class CompanyApprovalBackend(ModelBackend):
    def user_can_authenticate(self, user):
        return super().user_can_authenticate(user) and (
            user.role != Role.COMPANY
            or Company.objects.filter(user_id=user.pk, status=CompanyStatus.APPROVED).exists()
        )

    async def aauthenticate(self, request, username=None, password=None, **kwargs):
        return await sync_to_async(self.authenticate)(request, username, password, **kwargs)

    async def aget_user(self, user_id):
        return await sync_to_async(self.get_user)(user_id)
