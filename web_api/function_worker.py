"""Isolated exact calculation child. JSON in; trusted pickle out over private pipes."""
import json
import pickle
import sys
from web_api.jobs import worker


class Event:
    def is_set(self):
        return False


class Output:
    def send(self, message):
        if message[0] != 'phase':
            pickle.dump(message, sys.stdout.buffer, protocol=5)
            sys.stdout.buffer.flush()

    def close(self):
        pass


if __name__ == '__main__':
    data = json.load(sys.stdin)
    worker(data['problem'], data['kind'], Event(), Output())
