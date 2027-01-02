import { BaseAPI } from "../base/base-clients";
import { route } from "../base/route";
import { ValidationResponse } from "~/lib/api/types/response";

const prefix = "/api";

const routes = {
  group: (name: string) => route(`${prefix}/validators/group`, { name }),
  user: (name: string) => route(`${prefix}/validators/user/name`, { name }),
  email: (email: string) => route(`${prefix}/validators/user/email`, { email }),
  recipe: (groupId: string, name: string) => route(`${prefix}/validators/group/recipe`, { group_id: groupId, name }),
};

export class ValidatorsApi extends BaseAPI {
  async group(name: string) {
    return await this.requests.get<ValidationResponse>(routes.group(name));
  }

  async username(name: string) {
    return await this.requests.get<ValidationResponse>(routes.user(name));
  }

  async email(email: string) {
    return await this.requests.get<ValidationResponse>(routes.email(email));
  }

  async recipe(groupId: string, name: string) {
    return await this.requests.get<ValidationResponse>(routes.recipe(groupId, name));
  }
}
