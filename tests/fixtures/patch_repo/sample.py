CONFIG = {"mode": "basic"}


def standalone(value):
    total = value + 1
    return total


class Worker:
    kind = "worker"

    def process(self, item):
        result = item.strip()
        if not result:
            return "empty"
        return result.upper()

    def reset(self):
        self.state = None
        return self.state


def helper(flag):
    if flag:
        return "yes"
    return "no"
