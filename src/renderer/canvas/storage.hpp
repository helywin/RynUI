#pragma once

#include <array>
#include <cstdint>
#include <cstring>
#include <memory>
#include <span>
#include <stdexcept>
#include <unordered_map>
#include <vector>

namespace ryn::detail::canvas {

struct Pixel final {
    std::uint8_t r{};
    std::uint8_t g{};
    std::uint8_t b{};
    std::uint8_t a{};
    friend bool operator==(Pixel, Pixel) = default;
};

static_assert(sizeof(Pixel) == 4);
using Surface = std::vector<Pixel>;

enum class Kind { quad, glyph, glyphTexture, image, imageTexture, effect, link, field, stop, cap, weights, target };

struct Storage final {
    explicit Storage(Kind kind, std::size_t size, std::uint32_t w, std::uint32_t h) : kind(kind), width(w), height(h) {
        if (kind == Kind::target) {
            pixels.resize(size / sizeof(Pixel));
        } else {
            bytes.resize(size);
        }
    }

    template <class T> [[nodiscard]] T read(std::size_t index) const {
        if (index >= bytes.size() / sizeof(T)) {
            throw std::out_of_range("Canvas instance index");
        }
        T value;
        std::memcpy(&value, bytes.data() + index * sizeof(T), sizeof(T));
        return value;
    }

    Kind kind;
    std::uint64_t revision{};
    std::uint32_t width;
    std::uint32_t height;
    std::vector<std::byte> bytes;
    Surface pixels;
};

// The pool owns every opaque handle. Uploads snapshot just the changed ranges,
// including tightly packed subrectangles of the glyph atlas. No live resource
// changes until all destinations have passed preflight at commit.
class Pool final {
public:
    void* create(Kind kind, std::size_t size, std::uint32_t width = 0, std::uint32_t height = 0);
    void release(Kind kind, void* handle) noexcept;
    Storage* find(Kind kind, void* handle) const noexcept;
    Storage& get(Kind kind, void* handle) const;
    bool write(Kind kind, void* handle, std::size_t offset, std::span<const std::byte> bytes);
    void rows(Storage& target, std::size_t offset, std::size_t pitch, const std::byte* source, std::size_t sourcePitch,
              std::size_t rowBytes, std::size_t height);
    bool begin() noexcept;
    bool commit() noexcept;
    void cancel() noexcept;

    bool uploading() const noexcept {
        return active_;
    }

private:
    struct Pending final {
        Storage* target;
        std::size_t offset;
        std::size_t pitch;
        std::size_t rowBytes;
        std::vector<std::byte> data;
    };

    bool active_{};
    std::uint64_t revision_{};
    std::unordered_map<void*, std::unique_ptr<Storage>> owned_;
    std::vector<Pending> pending_;
};
} // namespace ryn::detail::canvas
