import { flushPromises, mount } from "@vue/test-utils";
import { ref } from "vue";
import { beforeEach, describe, expect, test, vi } from "vitest";
import RecipePageInfoCardMedia from "./RecipePageInfoCardMedia.vue";
import type { RecipeOut } from "~/lib/api/types/recipe";

vi.mock("~/composables/api", () => ({
  useStaticRoutes: () => ({ recipeVideo: (id: string, version: string) => `/video/${id}?version=${version}` }),
}));
vi.mock("./RecipePageInfoCardImage.vue", () => ({ default: { template: "<div data-test=\"image\" />" } }));
vi.stubGlobal("useDisplay", () => ({ xs: ref(false) }));

const CarouselStub = {
  name: "CarouselStub",
  props: ["modelValue"],
  emits: ["update:modelValue"],
  template: "<div data-test=\"carousel\"><slot /></div>",
};

function mountMedia(media: Partial<RecipeOut>) {
  return mount(RecipePageInfoCardMedia, {
    props: { recipe: { id: "recipe-1", name: "Pancakes", image: null, video: null, ...media } as RecipeOut },
    global: {
      stubs: {
        "v-carousel": CarouselStub,
        "v-carousel-item": { template: "<div><slot /></div>" },
      },
    },
  });
}

describe("RecipePageInfoCardMedia", () => {
  const pause = vi.fn();
  const play = vi.fn();

  beforeEach(() => {
    pause.mockClear();
    play.mockReset().mockResolvedValue(undefined);
    // jsdom has no media playback
    HTMLMediaElement.prototype.pause = pause;
    HTMLMediaElement.prototype.play = play;
  });

  test("shows only the image when there is no video", () => {
    const wrapper = mountMedia({ image: "abc" });

    expect(wrapper.find("[data-test=carousel]").exists()).toBe(false);
    expect(wrapper.find("[data-test=image]").exists()).toBe(true);
    expect(wrapper.find("video").exists()).toBe(false);
  });

  test("shows only the video when there is no image", () => {
    const wrapper = mountMedia({ video: "abc" });

    expect(wrapper.find("[data-test=carousel]").exists()).toBe(false);
    expect(wrapper.find("[data-test=image]").exists()).toBe(false);
    expect(wrapper.find("video").attributes("src")).toBe("/video/recipe-1?version=abc");
    expect(wrapper.find("video").attributes("loop")).toBeDefined();
    expect(play).not.toHaveBeenCalled();
  });

  test("shows both in a carousel, plays the video when it is shown and pauses it when it is swiped away", async () => {
    const wrapper = mountMedia({ image: "abc", video: "def" });
    const carousel = wrapper.findComponent(CarouselStub);

    expect(wrapper.find("[data-test=image]").exists()).toBe(true);
    expect(wrapper.find("video").exists()).toBe(true);

    expect(play).not.toHaveBeenCalled();
    pause.mockClear();

    await carousel.vm.$emit("update:modelValue", "video");
    expect(play).toHaveBeenCalledOnce();
    expect(pause).not.toHaveBeenCalled();

    await carousel.vm.$emit("update:modelValue", "image");
    expect(pause).toHaveBeenCalledOnce();
  });

  test("plays the video muted when the browser blocks autoplay with sound", async () => {
    play.mockRejectedValueOnce(new DOMException("blocked", "NotAllowedError"));
    const wrapper = mountMedia({ image: "abc", video: "def" });

    await wrapper.findComponent(CarouselStub).vm.$emit("update:modelValue", "video");
    await flushPromises();

    expect(play).toHaveBeenCalledTimes(2);
    expect(wrapper.find("video").element.muted).toBe(true);
  });
});
