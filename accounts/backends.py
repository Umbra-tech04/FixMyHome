from asgiref.sync import sync_to_async
from django.contrib.auth.backends import ModelBackend

from accounts.models import Company, CompanyStatus, Role


def company_login_allowed(user):
    return user.role != Role.COMPANY or Company.objects.filter(
        user_id=user.pk, status=CompanyStatus.APPROVED,
    ).exists()


class CompanyApprovalBackend(ModelBackend):
    def get_user(self, user_id):
        user = super().get_user(user_id)
        if user is not None and company_login_allowed(user):
            return user

    async def aget_user(self, user_id):
        return await sync_to_async(self.get_user)(user_id)
