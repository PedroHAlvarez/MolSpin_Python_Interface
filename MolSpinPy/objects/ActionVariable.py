from MolSpinPy import utility
from MolSpinPy import maths
class ActionVariable:
    def __init__(self, prop):
        self.fget = prop.fget
        self.fset = prop.fset
        self.name = prop.fget.__name__
        self.owner = None
    def __set_name__(self,owner,name):
        self.owner = owner
    def __get__(self, instance, owner):
        if instance is None:
            return self
        return BoundVariable(instance,self)
    def __set__(self, instance, value):
        if self.fset is None:
            raise AttributeError(f"{self.name} is read-only")
        self.fset(instance, value)


    #def __getattr__(self, name):
    #    return getattr(self._target, name)
    #def __repr__(self):
    #    return f"Wrapper"
class DictionaryBoundVariable:
    def __init__(self, registry, key, **kwargs):
        self.registry = registry
        self.key = key
        self.name = key
        self.sep = kwargs.get('sep', ' ')
        self.type = 'None'
    def _get_target(self):
        keys = self.key.split('.')
        current = self.registry
        for key in keys[:-1]:
            key_l = key.lower()
            og_keys = [dict_key for dict_key in current.keys()]
            all_keys = [dict_key.lower() for dict_key in og_keys]
            try:
                idx = all_keys.index(key_l)
            except ValueError:
                raise f"key {self.key} not valid, error is at {key}"
            current = current[og_keys[idx]]
        return current,keys[-1].lower() if len(keys) > 1 else keys[0].lower()
    #will need to change this properly to handle all the different data types
    @property
    def value(self):
        container,final_key = self._get_target()
        val = container[final_key]
        if isinstance(val, maths.tensor.Tensor):
            self.type = 'matrix'
            return val
        if isinstance(val, maths.vector.Vector):
            self.type = 'vec'
            return val.value
        if isinstance(val, maths.list.List):
            self.type = 'list'
            return val.value
        if isinstance(val, (int, float)):
            self.type = 'float'
            return float(val)
        if not isinstance(val, str):
            self.type = 'str'
            return val

        t, v, c = utility.regex_functions.GetType(val)
        if t == 'float':
            val = float(val)
        elif t == 'vec':
            val = maths.vector.Vector(val).value
        elif t == 'matrix':
            val = maths.tensor.CreateTensor(c, v)
        elif t == 'list':
            val = maths.list.List(val, sep=self.sep).value
        elif t == 'str':
            val = val
        else:
            raise ValueError("Type not supported")
        self.type = t
        return val

    @value.setter
    def value(self,val):
        container,final_key = self._get_target()
        item = container[final_key]
        if isinstance(val, str):
            container[final_key] = val
        elif isinstance(item, maths.tensor.Tensor):
            if not isinstance(val, maths.tensor.Tensor):
                val = maths.tensor.Matrix(
                    maths.tensor.Tensor.convert_numpy_array_to_input_string(val)
                )
            container[final_key] = val
        elif isinstance(item, maths.vector.Vector):
            item._values = val
        elif isinstance(item, maths.list.List):
            item._values = val
        elif self.type == 'matrix':
            if not isinstance(val, maths.tensor.Tensor):
                val = maths.tensor.Matrix(
                    maths.tensor.Tensor.convert_numpy_array_to_input_string(val)
                )
            container[final_key] = val
        elif hasattr(val, 'render_to_string'):
            container[final_key] = val.render_to_string()
        elif self.type == 'list':
            container[final_key] = self.sep.join(map(str,val))
        elif self.type == 'vec':
            container[final_key] = self.sep.join(map(str,val))
        else:
            container[final_key] = str(val)

    def __repr__(self):
        return f"DictHandle({self.key}: {self.value})"
    
    @classmethod
    def test_create(cls,registry, key, **kwargs):
        try:
            handle = cls(registry, key, **kwargs)
            _ = handle.value
            return True
        except Exception as e:
            print(f"Error creating DictionaryBoundVariable for key '{key}': {e}")
            return False
    
class BoundVariable:
    def __init__(self, instance, descriptor : ActionVariable):
        self.instance = instance
        self.descriptor = descriptor
    @property
    def name(self):
        owner = getattr(self.instance, 'name', type(self.instance).__name__)
        return f"{owner}.{self.descriptor.name}"
    @property
    def attribute(self):
        return self.descriptor.name
    @property
    def value(self):
        return self.descriptor.fget(self.instance)
    @value.setter
    def value(self,val):
        if self.descriptor.fset is None:
            raise AttributeError(f"Variable '{self.descriptor.name}' is read-only")
        self.descriptor.fset(self.instance,val)
    def __str__(self): return str(self.value)
    def __repr__(self): return f"Handle({self.value})"

    def __eq__(self, other): return self.value == other
    def __lt__(self, other): return self.value < other
    def __gt__(self, other): return self.value > other

    def __new__(cls,instance,descriptor):
        target = descriptor.fget(instance)
        t_type = type(target)

        proxy_name = f"Bound_{t_type.__name__}"
        proxy_class = type(proxy_name, (cls,t_type), {})
        return super(BoundVariable,proxy_class).__new__(proxy_class)
    
    #def __add__(self, other): return self.value + other
    #def __radd__(self, other): return other + self.value
    #def __float__(self, other)