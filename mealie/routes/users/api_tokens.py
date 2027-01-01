from datetime import timedelta

from fastapi import HTTPException, status

from mealie.core.security import create_access_token
from mealie.core.security.tokens import hash_token
from mealie.routes._base import BaseUserController, controller
from mealie.routes._base.permissions import forbidden
from mealie.routes._base.routers import UserAPIRouter
from mealie.schema.user import (
    CreateToken,
    DeleteTokenResponse,
    LongLiveTokenCreateResponse,
    LongLiveTokenIn,
    LongLiveTokenInDB,
)

router = UserAPIRouter(prefix="/users", tags=["Users: Tokens"])


@controller(router)
class UserApiTokensController(BaseUserController):
    @router.post("/api-tokens", status_code=status.HTTP_201_CREATED, response_model=LongLiveTokenCreateResponse)
    def create_api_token(
        self,
        token_params: LongLiveTokenIn,
    ):
        """Create api_token in the Database"""

        token_data = {
            "long_token": True,
            "id": str(self.user.id),
            "name": token_params.name,
            "integration_id": token_params.integration_id,
        }

        five_years = timedelta(1825)
        token, _ = create_access_token(token_data, five_years)

        token_model = CreateToken(
            name=token_params.name,
            token=hash_token(token),
            user_id=self.user.id,
        )

        new_token_in_db = self.repos.api_tokens.create(token_model)

        if new_token_in_db:
            # The database holds the hash, so the response carries the token the client keeps.
            response = LongLiveTokenCreateResponse.model_validate(new_token_in_db)
            response.token = token
            return response

    @router.delete("/api-tokens/{token_id}", response_model=DeleteTokenResponse)
    def delete_api_token(self, token_id: int):
        """Delete api_token from the Database"""
        token: LongLiveTokenInDB = self.repos.api_tokens.get_one(token_id)

        if not token:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Could not locate token with id '{token_id}' in database")

        # Ownership is by user id. Comparing emails happened to work since they're unique, but it
        # keys authorization on a mutable field and loads the user relationship to do it.
        if token.user_id == self.user.id:
            deleted_token = self.repos.api_tokens.delete(token_id)
            return DeleteTokenResponse(token_delete=deleted_token.name)
        else:
            raise forbidden()
