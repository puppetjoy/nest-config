#include <stdint.h>
#include "check.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <vulkan/vulkan.h>
#define VK(x)                                                                  \
  do {                                                                         \
    VkResult r = (x);                                                          \
    if (r) {                                                                   \
      fprintf(stderr, "%s returned %d\n", #x, r);                              \
      exit(2);                                                                 \
    }                                                                          \
  } while (0)
#define INIT(x) .sType = VK_STRUCTURE_TYPE_##x
static VkPhysicalDeviceMemoryProperties mem;
static VkDevice d;
enum { N = 1048576, B = N * 4 };
typedef struct {
  VkBuffer b;
  VkDeviceMemory m;
} Buf;
static Buf buf(int local) {
  Buf a;
  VkMemoryRequirements req;
  VK(vkCreateBuffer(
      d,
      &(VkBufferCreateInfo){
          INIT(BUFFER_CREATE_INFO), .size = B,
          .usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT |
                   VK_BUFFER_USAGE_TRANSFER_DST_BIT |
                   (local ? VK_BUFFER_USAGE_STORAGE_BUFFER_BIT : 0)},
      NULL, &a.b));
  vkGetBufferMemoryRequirements(d, a.b, &req);
  uint32_t flags = local ? VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT
                         : VK_MEMORY_PROPERTY_HOST_COHERENT_BIT |
                               VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT;
  for (uint32_t i = 0; i < mem.memoryTypeCount; i++) {
    uint32_t f = mem.memoryTypes[i].propertyFlags;
    if (!(req.memoryTypeBits & (1u << i)) || (f & flags) != flags ||
        (!local && (f & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)))
      continue;
    VK(vkAllocateMemory(d,
                        &(VkMemoryAllocateInfo){INIT(MEMORY_ALLOCATE_INFO),
                                                .allocationSize = req.size,
                                                .memoryTypeIndex = i},
                        NULL, &a.m));
    VK(vkBindBufferMemory(d, a.b, a.m, 0));
    printf("local=%d heap=%u type=%u flags=%x\n", local,
           mem.memoryTypes[i].heapIndex, i, f);
    return a;
  }
  exit(3);
}
static void barrier(VkCommandBuffer c, VkPipelineStageFlags s,
                    VkPipelineStageFlags t, VkAccessFlags a, VkAccessFlags b) {
  vkCmdPipelineBarrier(c, s, t, 0, 1,
                       &(VkMemoryBarrier){INIT(MEMORY_BARRIER),
                                          .srcAccessMask = a,
                                          .dstAccessMask = b},
                       0, NULL, 0, NULL);
}
static uint32_t input(uint32_t i, uint32_t k) {
  return (i * 1664525u + 1013904223u) ^ (k * 0x31415927u);
}
int main(int argc, char **argv) {
  if (argc != 2 || strcmp(argv[1], "--dispatch"))
    return 64;
  alarm(45);
  setbuf(stdout, NULL);
  VkInstance inst;
  VK(vkCreateInstance(
      &(VkInstanceCreateInfo){
          INIT(INSTANCE_CREATE_INFO),
          .pApplicationInfo =
              &(VkApplicationInfo){INIT(APPLICATION_INFO),
                                   .apiVersion = VK_API_VERSION_1_1}},
      NULL, &inst));
  VkPhysicalDevice gpu = VK_NULL_HANDLE, list[16];
  uint32_t count = 16;
  VK(vkEnumeratePhysicalDevices(inst, &count, list));
  for (unsigned i = 0; i < count; i++) {
    VkPhysicalDeviceProperties p;
    vkGetPhysicalDeviceProperties(list[i], &p);
    if (p.vendorID == 0x1002 && p.deviceID == 0x7480 &&
        p.deviceType == VK_PHYSICAL_DEVICE_TYPE_DISCRETE_GPU) {
      gpu = list[i];
      printf("%s %04x:%04x\n", p.deviceName, p.vendorID, p.deviceID);
    }
  }
  if (!gpu)
    return 4;
  vkGetPhysicalDeviceMemoryProperties(gpu, &mem);
  VkQueueFamilyProperties q[32];
  count = 32;
  vkGetPhysicalDeviceQueueFamilyProperties(gpu, &count, q);
  unsigned f = 0;
  while (f < count && !(q[f].queueFlags & VK_QUEUE_COMPUTE_BIT))
    f++;
  if (f == count)
    return 5;
  float one = 1;
  VkDeviceQueueCreateInfo qi = {INIT(DEVICE_QUEUE_CREATE_INFO),
                                .queueFamilyIndex = f, .queueCount = 1,
                                .pQueuePriorities = &one};
  VK(vkCreateDevice(gpu,
                    &(VkDeviceCreateInfo){INIT(DEVICE_CREATE_INFO),
                                          .queueCreateInfoCount = 1,
                                          .pQueueCreateInfos = &qi},
                    NULL, &d));
  VkQueue queue;
  vkGetDeviceQueue(d, f, 0, &queue);
  Buf src = buf(0), dst = buf(0), v = buf(1);
  void *s, *o;
  VK(vkMapMemory(d, src.m, 0, B, 0, &s));
  VK(vkMapMemory(d, dst.m, 0, B, 0, &o));
  VkDescriptorSetLayout dl;
  VkDescriptorSetLayoutBinding binding = {0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
                                          1, VK_SHADER_STAGE_COMPUTE_BIT, NULL};
  VK(vkCreateDescriptorSetLayout(d,
                                 &(VkDescriptorSetLayoutCreateInfo){
                                     INIT(DESCRIPTOR_SET_LAYOUT_CREATE_INFO),
                                     .bindingCount = 1, .pBindings = &binding},
                                 NULL, &dl));
  VkDescriptorPool dp;
  VkDescriptorPoolSize size = {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1};
  VK(vkCreateDescriptorPool(d,
                            &(VkDescriptorPoolCreateInfo){
                                INIT(DESCRIPTOR_POOL_CREATE_INFO), .maxSets = 1,
                                .poolSizeCount = 1, .pPoolSizes = &size},
                            NULL, &dp));
  VkDescriptorSet ds;
  VK(vkAllocateDescriptorSets(d,
                              &(VkDescriptorSetAllocateInfo){
                                  INIT(DESCRIPTOR_SET_ALLOCATE_INFO),
                                  .descriptorPool = dp, .descriptorSetCount = 1,
                                  .pSetLayouts = &dl},
                              &ds));
  VkDescriptorBufferInfo bi = {v.b, 0, B};
  vkUpdateDescriptorSets(
      d, 1,
      &(VkWriteDescriptorSet){INIT(WRITE_DESCRIPTOR_SET), .dstSet = ds,
                              .descriptorType =
                                  VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
                              .descriptorCount = 1, .pBufferInfo = &bi},
      0, NULL);
  VkShaderModule mod;
  VK(vkCreateShaderModule(
      d,
      &(VkShaderModuleCreateInfo){INIT(SHADER_MODULE_CREATE_INFO),
                                  .codeSize = sizeof(shader), .pCode = shader},
      NULL, &mod));
  VkPipelineLayout layout;
  VkPushConstantRange range = {VK_SHADER_STAGE_COMPUTE_BIT, 0, 4};
  VK(vkCreatePipelineLayout(
      d,
      &(VkPipelineLayoutCreateInfo){INIT(PIPELINE_LAYOUT_CREATE_INFO),
                                    .setLayoutCount = 1, .pSetLayouts = &dl,
                                    .pushConstantRangeCount = 1,
                                    .pPushConstantRanges = &range},
      NULL, &layout));
  VkPipeline pipe;
  VK(vkCreateComputePipelines(
      d, VK_NULL_HANDLE, 1,
      &(VkComputePipelineCreateInfo){
          INIT(COMPUTE_PIPELINE_CREATE_INFO), .layout = layout,
          .stage = {INIT(PIPELINE_SHADER_STAGE_CREATE_INFO),
                    .stage = VK_SHADER_STAGE_COMPUTE_BIT, .module = mod,
                    .pName = "main"}},
      NULL, &pipe));
  VkCommandPool cp;
  VK(vkCreateCommandPool(
      d,
      &(VkCommandPoolCreateInfo){INIT(COMMAND_POOL_CREATE_INFO),
                                 .queueFamilyIndex = f},
      NULL, &cp));
  VkCommandBuffer c;
  VK(vkAllocateCommandBuffers(d,
                              &(VkCommandBufferAllocateInfo){
                                  INIT(COMMAND_BUFFER_ALLOCATE_INFO),
                                  .commandPool = cp, .commandBufferCount = 1},
                              &c));
  VkFence fence;
  VK(vkCreateFence(d, &(VkFenceCreateInfo){INIT(FENCE_CREATE_INFO)}, NULL,
                   &fence));
  for (unsigned k = 0; k < 8; k++) {
    uint32_t salt = 0x731ae505u + k;
    for (unsigned i = 0; i < N; i++)
      ((uint32_t *)s)[i] = input(i, k);
    memset(o, 0xa5, B);
    VK(vkResetCommandPool(d, cp, 0));
    VK(vkBeginCommandBuffer(
        c, &(VkCommandBufferBeginInfo){INIT(COMMAND_BUFFER_BEGIN_INFO)}));
    VkBufferCopy copy = {0, 0, B};
    vkCmdCopyBuffer(c, src.b, v.b, 1, &copy);
    barrier(c, VK_PIPELINE_STAGE_TRANSFER_BIT,
            VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT,
            VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT);
    vkCmdBindPipeline(c, VK_PIPELINE_BIND_POINT_COMPUTE, pipe);
    vkCmdBindDescriptorSets(c, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1,
                            &ds, 0, NULL);
    vkCmdPushConstants(c, layout, VK_SHADER_STAGE_COMPUTE_BIT, 0, 4, &salt);
    vkCmdDispatch(c, N / 64, 1, 1);
    barrier(c, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
            VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_SHADER_WRITE_BIT,
            VK_ACCESS_TRANSFER_READ_BIT);
    vkCmdCopyBuffer(c, v.b, dst.b, 1, &copy);
    barrier(c, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
            VK_ACCESS_TRANSFER_WRITE_BIT, VK_ACCESS_HOST_READ_BIT);
    VK(vkEndCommandBuffer(c));
    VK(vkResetFences(d, 1, &fence));
    VK(vkQueueSubmit(queue, 1,
                     &(VkSubmitInfo){INIT(SUBMIT_INFO), .commandBufferCount = 1,
                                     .pCommandBuffers = &c},
                     fence));
    VK(vkWaitForFences(d, 1, &fence, VK_TRUE, 4000000000ULL));
    for (unsigned i = 0; i < N; i++) {
      uint32_t expected = (input(i, k) ^ (i * 0x9e3779b9u)) + salt,
               got = ((uint32_t *)o)[i];
      if (expected != got) {
        fprintf(stderr, "pass=%u word=%u expected=%08x got=%08x\n", k, i,
                expected, got);
        return 6;
      }
    }
    printf("pass %u: %u bytes match\n", k, B);
  }
  vkDestroyFence(d, fence, NULL);
  vkDestroyCommandPool(d, cp, NULL);
  vkDestroyPipeline(d, pipe, NULL);
  vkDestroyPipelineLayout(d, layout, NULL);
  vkDestroyShaderModule(d, mod, NULL);
  vkDestroyDescriptorPool(d, dp, NULL);
  vkDestroyDescriptorSetLayout(d, dl, NULL);
  vkUnmapMemory(d, src.m);
  vkUnmapMemory(d, dst.m);
  Buf all[] = {src, dst, v};
  for (unsigned i = 0; i < 3; i++) {
    vkDestroyBuffer(d, all[i].b, NULL);
    vkFreeMemory(d, all[i].m, NULL);
  }
  vkDestroyDevice(d, NULL);
  vkDestroyInstance(inst, NULL);
  return 0;
}
