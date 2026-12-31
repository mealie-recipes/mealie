import type { AxiosRequestConfig } from "axios";
import { BaseCRUDAPI } from "../base/base-clients";
import type {
  MealPlanICalTokenOut,
  PlanEntryCreate,
  PlanEntryOut,
  PlanEntryReorderUpdate,
  PlanEntryUpdate,
  PlanSeriesOut,
  PlanSeriesScope,
  PlanWeekRepeatCreate,
  PlanWeekRepeatResult,
  RandomPlanEntryCreate,
} from "~/lib/api/types/meal-plan";

const prefix = "/api";

const routes = {
  mealplan: `${prefix}/households/mealplans`,
  random: `${prefix}/households/mealplans/random`,
  ical: `${prefix}/households/mealplans/ical`,
  reorder: `${prefix}/households/mealplans/reorder`,
  series: `${prefix}/households/mealplans/series`,
  mealplanId: (id: string | number) => `${prefix}/households/mealplans/${id}`,
};

export class MealPlanAPI extends BaseCRUDAPI<PlanEntryCreate, PlanEntryOut, PlanEntryUpdate> {
  override baseRoute = routes.mealplan;
  override itemRoute = routes.mealplanId;

  async setRandom(payload: RandomPlanEntryCreate) {
    return await this.requests.post<PlanEntryOut>(routes.random, payload);
  }

  async randomize(id: number) {
    return await this.requests.post<PlanEntryOut>(`${this.itemRoute(id)}/randomize`, undefined);
  }

  override async deleteOne(id: string | number, scopeOrConfig?: PlanSeriesScope | AxiosRequestConfig) {
    const config = typeof scopeOrConfig === "string" ? { params: { scope: scopeOrConfig } } : scopeOrConfig;
    return await super.deleteOne(id, config);
  }

  async getSeries() {
    return await this.requests.get<PlanSeriesOut[]>(routes.series);
  }

  async getServerDate() {
    return await this.requests.get<string>(`${routes.series}/today`);
  }

  async repeatWeek(payload: PlanWeekRepeatCreate) {
    return await this.requests.post<PlanWeekRepeatResult>(`${routes.series}/repeat-week`, payload);
  }

  async stopSeries(id: string) {
    return await this.requests.post<undefined>(`${routes.series}/${id}/stop`, {});
  }

  async getICalToken() {
    return await this.requests.get<MealPlanICalTokenOut>(routes.ical);
  }

  async createICalToken() {
    return await this.requests.post<MealPlanICalTokenOut>(routes.ical, {});
  }

  async deleteICalToken() {
    return await this.requests.delete<MealPlanICalTokenOut>(routes.ical);
  }

  async reorder(payload: PlanEntryReorderUpdate[]) {
    return await this.requests.put<undefined, PlanEntryReorderUpdate[]>(routes.reorder, payload);
  }
}
