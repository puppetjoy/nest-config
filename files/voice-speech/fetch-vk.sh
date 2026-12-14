#!/bin/bash
set -eu
test ! -f /nest/portage/distfiles/mesa-26.2.3.tar.xz && curl -fsSL --retry 2 https://distfiles.gentoo.org/distfiles/99/mesa-26.2.3.tar.xz -o mesa-26.2.3.tar.xz || cp /nest/portage/distfiles/mesa-26.2.3.tar.xz .
test ! -f /nest/portage/distfiles/vulkan-loader-1.4.357.0.tar.gz && curl -fsSL --retry 2 https://distfiles.gentoo.org/distfiles/ae/vulkan-loader-1.4.357.0.tar.gz -o vulkan-loader-1.4.357.0.tar.gz || cp /nest/portage/distfiles/vulkan-loader-1.4.357.0.tar.gz .
test ! -f /nest/portage/distfiles/vulkan-headers-1.4.357.0.tar.gz && curl -fsSL --retry 2 https://distfiles.gentoo.org/distfiles/ef/vulkan-headers-1.4.357.0.tar.gz -o vulkan-headers-1.4.357.0.tar.gz || cp /nest/portage/distfiles/vulkan-headers-1.4.357.0.tar.gz .
test ! -f /nest/portage/distfiles/mako-1.4.3.tar.gz && curl -fsSL --retry 2 https://distfiles.gentoo.org/distfiles/cf/mako-1.4.3.tar.gz -o mako-1.4.3.tar.gz || cp /nest/portage/distfiles/mako-1.4.3.tar.gz .
test ! -f /nest/portage/distfiles/ply-3.11.tar.gz && curl -fsSL --retry 2 https://distfiles.gentoo.org/distfiles/0c/ply-3.11.tar.gz -o ply-3.11.tar.gz || cp /nest/portage/distfiles/ply-3.11.tar.gz .
sha512sum -c vk.sha512
tar cf vk.tar vk.sha512 mesa-26.2.3.tar.xz vulkan-loader-1.4.357.0.tar.gz vulkan-headers-1.4.357.0.tar.gz mako-1.4.3.tar.gz ply-3.11.tar.gz
