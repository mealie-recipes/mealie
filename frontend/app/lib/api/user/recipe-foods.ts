import { BaseCRUDAPI } from "../base/base-clients";
import type {
  IngredientFoodCreate,
  IngredientFoodNutritionOut,
  IngredientFoodOut,
  IngredientFoodPortion,
} from "~/lib/api/types/recipe";

const prefix = "/api";

const routes = {
  food: `${prefix}/foods`,
  foodsFood: (tag: string) => `${prefix}/foods/${tag}`,
  foodsEmpty: `${prefix}/foods/empty`,
  merge: `${prefix}/foods/merge`,
  foodsNutrition: (id: string) => `${prefix}/foods/${id}/nutrition`,
  foodsPortions: (id: string) => `${prefix}/foods/${id}/portions`,
};

export class FoodAPI extends BaseCRUDAPI<IngredientFoodCreate, IngredientFoodOut> {
  baseRoute: string = routes.food;
  itemRoute = routes.foodsFood;

  async getEmpty() {
    return await this.requests.get<IngredientFoodOut[]>(routes.foodsEmpty);
  }

  async getNutrition(id: string) {
    return await this.requests.get<IngredientFoodNutritionOut>(routes.foodsNutrition(id));
  }

  async updatePortions(id: string, portions: IngredientFoodPortion[]) {
    return await this.requests.put<IngredientFoodNutritionOut, IngredientFoodPortion[]>(
      routes.foodsPortions(id),
      portions,
    );
  }

  merge(fromId: string, toId: string) {
    return this.requests.put<IngredientFoodOut>(routes.merge, { fromFood: fromId, toFood: toId });
  }
}
