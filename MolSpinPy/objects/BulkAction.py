from copy import deepcopy
from typing import Any, Callable, Dict, List, Optional, Sequence

from .ActionFunction import ActionScript
from .ActionObject import Action
from .ActionVariable import DictionaryBoundVariable

class BulkAction:
    def __init__(
        self,
        model: Dict[str, Any],
        path_transforms: Dict[str, Callable[[Any, Any], Any]],
        step_values: Sequence[Any],
    ):
        self.model = model
        self.path_transforms = path_transforms
        self.step_values = tuple(step_values)
        if not self.step_values:
            raise ValueError("Bulk actions require at least one step value.")

    def build_actions(self, action_cls: Optional[Callable[..., Any]] = None) -> List[Any]:
        if action_cls is None:
            action_cls = Action
        actions: List[Any] = []
        for path, transform_fn in self.path_transforms.items():
            initial_val = DictionaryBoundVariable(self.model, path).value
            per_step_values = [
                transform_fn(deepcopy(initial_val), step_val)
                for step_val in self.step_values
            ]
            step_tuple = tuple(per_step_values)
            n_vals = len(step_tuple)

            @ActionScript
            def _step_action(step, var, state, values: tuple, count: int):
                return values[step % count]

            actions.append(
                action_cls(
                    self.model,
                    _step_action,
                    key=path,
                    values=step_tuple,
                    count=n_vals,
                )
            )
        return actions

    def _get_by_path(self, model: Dict[str, Any], path: str) -> Any:
        cur = model
        for part in path.split('.'):
            if not isinstance(cur, dict) or part not in cur:
                raise KeyError(f"Path '{path}' not found in model.")
            cur = cur[part]
        return cur

    def add_to_manager(
            self,
            manager: Any,
            action_cls: Optional[Callable[..., Any]] = None
    ) -> List[Any]:
        actions = self.build_actions(action_cls=action_cls)
        for action in actions:
            manager.add_action(action)
        return actions

    
